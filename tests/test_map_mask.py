from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from whimbox.common.handle_lib import HANDLE_OBJ
from whimbox.map.mask.auto_viewport_provider import (
    HybridAutoCenterViewportProvider,
    _ZoomDetection,
    _zoom_scale_for_level,
)
from whimbox.map.mask.bigmap_match_diagnostics import BigMapMatchAnalysis
from whimbox.map.mask.bigmap_state_provider import (
    BigMapDetectionState,
    BigMapStateProvider,
)
from whimbox.map.mask.coordinate import point_to_visible, point_to_visible_in_circle
from whimbox.map.mask.local_provider import LocalJsonProvider
from whimbox.map.mask.minimap_tracker import MiniMapPositionTracker
from whimbox.map.mask.models import MapMaskPoint, MapMaskViewport
from whimbox.map.mask.pearpal_provider import OfficialPearPalProvider
from whimbox.map.mask.pearpal_auth import (
    PearPalAwardedState,
    PearPalCredentials,
    PearPalUserClient,
    decode_user_info,
    parse_login_storage,
)
from whimbox.map.mask.resource_paths import package_map_mask_dir
from whimbox.map.mask.region_detector import BigMapRegionDetector, _match_region_name
from whimbox.map.mask.service import (
    MapMaskService,
    _viewport_match_needs_region_ocr,
)
from whimbox.map.mask.viewport_provider import (
    MapMaskViewportProvider,
    ViewportResult,
    _resolve_viewport_mode,
)
from whimbox.rpc_method_groups import handle_map_mask_method


POINT = {
    "id": "pearpal_test",
    "label_id": "pearpal_10",
    "name": "Test warp spire",
    "map_name": "miraland",
    "image_x": 16497.5,
    "image_y": 14517.4,
    "icon": "marker.svg",
    "provider": "pearpal-debug",
    "detail": {},
}


def viewport() -> MapMaskViewport:
    image_width = 1920 * 0.637
    image_height = 1080 * 0.637
    return MapMaskViewport(
        map_name="miraland",
        image_left=16470.7 - image_width / 2,
        image_top=14495.0 - image_height / 2,
        image_width=image_width,
        image_height=image_height,
        screen_left=0,
        screen_top=0,
        screen_width=1920,
        screen_height=1080,
    )


class LocalJsonProviderTests(unittest.TestCase):
    def test_unknown_point_label_is_registered_and_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            points_path = Path(directory) / "points.local.json"
            points_path.write_text(
                json.dumps([POINT], ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"WHIMBOX_MAP_MASK_LOCAL_POINTS": str(points_path)},
                clear=False,
            ):
                provider = LocalJsonProvider()
                labels = {label.id: label for label in provider.list_labels()}
                points = provider.list_points(label_ids=["pearpal_10"])

        self.assertIn("pearpal_10", labels)
        self.assertTrue(labels["pearpal_10"].default_enabled)
        self.assertEqual([point.id for point in points], ["pearpal_test"])

    def test_packaged_sample_resources_exist(self) -> None:
        resource_dir = package_map_mask_dir()
        self.assertTrue((resource_dir / "labels.sample.json").is_file())
        self.assertTrue((resource_dir / "points.sample.json").is_file())
        self.assertTrue((resource_dir / "viewport_samples.sample.json").is_file())


class FakePearPalClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    def fetch_catalog(self, world_id: str):
        if self.fail:
            raise RuntimeError("public API unavailable")
        return {
            "data": {
                "list": [
                    {
                        "id": 2,
                        "name": "收集物",
                        "catalogs": [
                            {"id": 11, "name": "奇想星", "icon": "star.png"},
                            {"id": 12, "name": "\u7075\u611f\u9732\u73e0", "icon": "dewdrop.png"},
                            {"id": 999, "name": "阶段入口"},
                        ],
                    },
                    {
                        "id": 14,
                        "name": "宝箱",
                        "catalogs": [
                            {"id": 13, "name": "普通宝箱", "icon": "box.png"},
                        ],
                    },
                    {
                        "id": 15,
                        "name": "任务活动",
                        "catalogs": [
                            {"id": 20, "name": "阅读物", "icon": "read.png"},
                        ],
                    },
                ]
            }
        }, None

    def fetch_spawners(self, world_id: str):
        return [
            {"id": 100, "world_id": 1, "catalog": 11, "x": 100, "y": 200},
            {"id": 101, "world_id": 1, "catalog": 12, "x": 150, "y": 250},
            {"id": 102, "world_id": 1, "catalog": 20, "x": 200, "y": 300},
            {
                "id": 200,
                "world_id": 1,
                "catalog": 999,
                "x": 300,
                "y": 400,
                "stage_id": "stage-1",
            },
            {"id": 300, "world_id": 1, "catalog": 999, "x": 500, "y": 600},
        ], None

    def fetch_stage_spawners(self):
        return {
            "stage-1": [
                {"id": 201, "catalog": 13, "description": "阶段宝箱"},
            ]
        }, None


class FakeWanxiangPearPalClient(FakePearPalClient):
    def fetch_spawners(self, world_id: str):
        if str(world_id) != "4020034":
            return super().fetch_spawners(world_id)
        return [
            {
                "id": 400,
                "world_id": 4020034,
                "catalog": 244,
                "x": 100640.648268,
                "y": 57032.078271,
            },
            {
                "id": 401,
                "world_id": 4020034,
                "catalog": 245,
                "x": 120000,
                "y": 90000,
            },
            {
                "id": 402,
                "world_id": 4020034,
                "catalog": 20,
                "x": 140000,
                "y": 100000,
            },
            {
                "id": 403,
                "world_id": 4020034,
                "catalog": 13,
                "x": 160000,
                "y": 120000,
            },
        ], None


class FakePearPalUserClient:
    def fetch_awarded_state(self, credentials: PearPalCredentials):
        if credentials.openid != "12405094":
            raise RuntimeError("unexpected user")
        return PearPalAwardedState(
            star_ids=frozenset({"100"}),
            box_ids=frozenset(),
            dewdrop_ids=frozenset({"101"}),
            read_ids=frozenset({"102"}),
        )


class MutablePearPalUserClient:
    def __init__(self) -> None:
        self.calls = 0
        self.error: Exception | None = None
        self.awarded_state = PearPalAwardedState(
            star_ids=frozenset({"100"}),
            box_ids=frozenset(),
            dewdrop_ids=frozenset({"101"}),
        )

    def fetch_awarded_state(self, credentials: PearPalCredentials):
        if credentials.openid != "12405094":
            raise RuntimeError("unexpected user")
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.awarded_state


class OfficialPearPalProviderTests(unittest.TestCase):
    def test_listing_labels_does_not_start_point_loading(self) -> None:
        client = FakePearPalClient()
        client.fetch_catalog = Mock(wraps=client.fetch_catalog)
        provider = OfficialPearPalProvider(
            enabled=True,
            client=client,
            background=False,
        )

        labels = provider.list_labels()

        self.assertEqual(len(labels), 4)
        self.assertEqual(
            provider.get_data_status()["points_source"],
            "pearpal-public-idle",
        )
        client.fetch_catalog.assert_not_called()

        provider.list_points(label_ids=[])

        self.assertEqual(
            [call.args[0] for call in client.fetch_catalog.call_args_list],
            ["1", "12000043", "4020034", "10000001", "10000002", "10000010"],
        )
        self.assertEqual(
            provider.get_data_status()["points_source"],
            "pearpal-public-ready",
        )

    def test_loads_supported_collectibles_and_expands_stage_child(self) -> None:
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
        )

        labels = provider.list_labels()
        points = provider.list_points()
        point_by_id = {point.id: point for point in points}

        self.assertEqual(
            [label.id for label in labels],
            [
                "pearpal_star",
                "pearpal_dewdrop",
                "pearpal_box",
                "pearpal_read",
            ],
        )
        self.assertEqual(
            set(point_by_id),
            {
                "pearpal:100",
                "pearpal:101",
                "pearpal:102",
                "pearpal:201",
            },
        )
        self.assertEqual(point_by_id["pearpal:100"].label_id, "pearpal_star")
        self.assertAlmostEqual(
            point_by_id["pearpal:100"].image_x,
            2.2222222222222223,
        )
        self.assertAlmostEqual(
            point_by_id["pearpal:100"].image_y,
            4.444444444444445,
        )
        dewdrop = point_by_id["pearpal:101"]
        self.assertEqual(dewdrop.label_id, "pearpal_dewdrop")
        self.assertAlmostEqual(dewdrop.image_x, 3.3333333333333335)
        self.assertAlmostEqual(dewdrop.image_y, 5.555555555555555)
        self.assertEqual(point_by_id["pearpal:102"].label_id, "pearpal_read")
        stage_box = point_by_id["pearpal:201"]
        self.assertEqual(stage_box.label_id, "pearpal_box")
        self.assertAlmostEqual(stage_box.image_x, 6.666666666666667)
        self.assertAlmostEqual(stage_box.image_y, 8.88888888888889)
        self.assertEqual(stage_box.detail["parent_stage_id"], "stage-1")
        self.assertTrue(stage_box.detail["is_stage_expanded"])
        self.assertEqual(provider.get_data_status()["points_source"], "pearpal-public-ready")

    def test_current_api_anchor_maps_near_checkpoint_png_position(self) -> None:
        client = FakePearPalClient()
        client.fetch_spawners = Mock(
            return_value=(
                [
                    {
                        "id": 1399,
                        "world_id": 1,
                        "catalog": 11,
                        "x": 923326.871094,
                        "y": 895070.148438,
                    }
                ],
                None,
            )
        )
        client.fetch_stage_spawners = Mock(return_value=({}, None))
        provider = OfficialPearPalProvider(
            enabled=True,
            client=client,
            background=False,
        )

        point = provider.list_points()[0]

        self.assertEqual(point.id, "pearpal:1399")
        self.assertAlmostEqual(point.image_x, 20526.281163, delta=15.0)
        self.assertAlmostEqual(point.image_y, 19892.919618, delta=15.0)

    def test_filters_by_label_and_map(self) -> None:
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
        )

        stars = provider.list_points(label_ids=["pearpal_star"], map_name="miraland")

        self.assertEqual([point.id for point in stars], ["pearpal:100"])
        self.assertEqual(provider.list_points(map_name="unsupported"), [])
        self.assertEqual(provider.list_points(label_ids=[]), [])

    def test_loads_and_filters_wanxiang_collectibles(self) -> None:
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakeWanxiangPearPalClient(),
            background=False,
        )

        points = provider.list_points(map_name="wanxiang")
        point_by_id = {point.id: point for point in points}

        self.assertEqual(
            set(point_by_id),
            {
                "pearpal:4020034:400",
                "pearpal:4020034:401",
                "pearpal:4020034:402",
                "pearpal:4020034:403",
            },
        )
        self.assertEqual(point_by_id["pearpal:4020034:400"].label_id, "pearpal_star")
        self.assertEqual(point_by_id["pearpal:4020034:401"].label_id, "pearpal_dewdrop")
        self.assertEqual(point_by_id["pearpal:4020034:402"].label_id, "pearpal_read")
        self.assertEqual(point_by_id["pearpal:4020034:403"].label_id, "pearpal_box")
        self.assertAlmostEqual(
            point_by_id["pearpal:4020034:400"].image_x,
            100640.648268 * 2 / 90,
        )
        self.assertAlmostEqual(
            point_by_id["pearpal:4020034:400"].image_y,
            57032.078271 * 2 / 90,
        )
        self.assertTrue(all(point.map_name == "wanxiang" for point in points))
        self.assertFalse(
            any(point.map_name == "wanxiang" for point in provider.list_points(map_name="miraland"))
        )

    def test_public_api_error_is_reported_without_sample_fallback(self) -> None:
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(fail=True),
            background=False,
        )

        self.assertEqual(provider.list_points(), [])
        status = provider.get_data_status()
        self.assertEqual(status["points_source"], "pearpal-public-error")
        self.assertIn("public API unavailable", status["points_error"])


class BigMapRegionDetectorTests(unittest.TestCase):
    def test_matches_supported_region_name_from_ocr_text(self) -> None:
        self.assertEqual(_match_region_name("当前区域：万相境"), "万相境")
        self.assertEqual(_match_region_name(" 花愿镇 "), "花愿镇")
        self.assertIsNone(_match_region_name("无法识别"))

    @patch("whimbox.map.mask.region_detector._ocr_region_name")
    def test_switches_between_miraland_and_wanxiang(self, ocr_region_name) -> None:
        detector = BigMapRegionDetector()
        ocr_region_name.return_value = "万相境"

        map_name, changed = detector.update(None, is_bigmap_open=True)

        self.assertEqual(map_name, "wanxiang")
        self.assertTrue(changed)
        detector.update(None, is_bigmap_open=False)
        ocr_region_name.return_value = "花愿镇"

        map_name, changed = detector.update(None, is_bigmap_open=True)

        self.assertEqual(map_name, "miraland")
        self.assertTrue(changed)

    @patch("whimbox.map.mask.region_detector._ocr_region_name")
    def test_confirmed_cached_map_skips_region_ocr(self, ocr_region_name) -> None:
        detector = BigMapRegionDetector()
        detector.request_refresh()

        detector.confirm_current_map()
        map_name, changed = detector.update(None, is_bigmap_open=True)

        self.assertEqual(map_name, "miraland")
        self.assertFalse(changed)
        ocr_region_name.assert_not_called()

    def test_prefix_fallback_matches_four_plus_char_regions(self) -> None:
        self.assertEqual(_match_region_name("花焰群"), "花焰群岛")
        self.assertEqual(_match_region_name("悲木空鸣"), "悲木空鸣地")

    @patch("whimbox.map.mask.region_detector._ocr_region_name")
    def test_periodic_recheck_switches_map_after_two_seconds(self, ocr_region_name) -> None:
        detector = BigMapRegionDetector()
        fake_now = [100.0]

        def monotonic() -> float:
            return fake_now[0]

        with patch("whimbox.map.mask.region_detector.time.monotonic", side_effect=monotonic):
            ocr_region_name.return_value = "花愿镇"
            map_name, changed = detector.update(None, is_bigmap_open=True)
            self.assertEqual(map_name, "miraland")
            self.assertFalse(changed)

            # 2秒内保持缓存，不重复 OCR
            fake_now[0] = 101.0
            ocr_region_name.return_value = "万相境"
            map_name, changed = detector.update(None, is_bigmap_open=True)
            self.assertEqual(map_name, "miraland")
            self.assertFalse(changed)
            self.assertEqual(ocr_region_name.call_count, 1)

            # 超过2秒后自动复查区域名并切换到新地图
            fake_now[0] = 102.5
            map_name, changed = detector.update(None, is_bigmap_open=True)
            self.assertEqual(map_name, "wanxiang")
            self.assertTrue(changed)
            self.assertEqual(ocr_region_name.call_count, 2)

    @patch("whimbox.map.mask.region_detector._ocr_region_name")
    def test_confirm_current_map_every_frame_does_not_block_island_switch(self, ocr_region_name) -> None:
        detector = BigMapRegionDetector()
        fake_now = [200.0]

        def monotonic() -> float:
            return fake_now[0]

        with patch("whimbox.map.mask.region_detector.time.monotonic", side_effect=monotonic):
            ocr_region_name.return_value = "丹青屿"
            map_name, changed = detector.update(None, is_bigmap_open=True)
            self.assertEqual(map_name, "danqing")
            self.assertTrue(changed)
            detector.confirm_current_map()

            # 模拟每帧地形匹配成功持续调用 confirm_current_map()
            for t in (200.1, 200.5, 201.0, 201.8):
                fake_now[0] = t
                ocr_region_name.return_value = "花焰群岛"
                map_name, changed = detector.update(None, is_bigmap_open=True)
                self.assertEqual(map_name, "danqing")
                self.assertFalse(changed)
                detector.confirm_current_map()

            # 满 2 秒后即使持续 confirm_current_map()，也必须触发周期复查并切换到花焰群岛
            fake_now[0] = 202.1
            map_name, changed = detector.update(None, is_bigmap_open=True)
            self.assertEqual(map_name, "firework")
            self.assertTrue(changed)

    def test_ocr_region_name_enlarged_fallback_uses_ocr_engine(self) -> None:
        from whimbox.map.mask.region_detector import _ocr_region_name

        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with (
            patch("whimbox.interaction.interaction_core.itt.ocr_single_line", return_value=""),
            patch("whimbox.interaction.interaction_core.ocr.get_all_texts", return_value="无忧岛") as get_texts,
        ):
            result = _ocr_region_name(frame)
        self.assertEqual(result, "无忧岛")
        get_texts.assert_called_once()


class PearPalUserStateTests(unittest.TestCase):
    def test_user_client_uses_region_specific_api_and_client_id(self) -> None:
        cn_client = PearPalUserClient(region="cn")
        oversea_client = PearPalUserClient(region="oversea")

        self.assertEqual(cn_client.client_id, 1106)
        self.assertEqual(
            cn_client.user_info_url,
            "https://myl-api.nuanpaper.com/v1/strategy/map/user/info",
        )
        self.assertEqual(oversea_client.client_id, 1116)
        self.assertEqual(
            oversea_client.user_info_url,
            "https://pearpal-api.infoldgames.com/v1/strategy/map/user/info",
        )

    def test_parses_login_storage_and_user_info_ids(self) -> None:
        credentials = parse_login_storage(
            '{"token":"abcDEF0123456789","time":1786062221854}',
            '"12405094"',
        )
        awarded = decode_user_info(
            {
                "code": 0,
                "data": {
                    "star": [100, "101", None],
                    "box": [201, 202],
                    "dewdrop": [301, 302],
                    "read": [401, 402],
                },
            }
        )

        self.assertEqual(credentials.openid, "12405094")
        self.assertEqual(credentials.masked_openid, "12****94")
        self.assertEqual(awarded.star_ids, frozenset({"100", "101"}))
        self.assertEqual(awarded.box_ids, frozenset({"201", "202"}))
        self.assertEqual(awarded.dewdrop_ids, frozenset({"301", "302"}))
        self.assertEqual(awarded.read_ids, frozenset({"401", "402"}))

    def test_login_filters_awarded_points_and_can_show_them(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=FakePearPalUserClient(),
            auth_background=False,
        )
        self.assertEqual(
            {point.id for point in provider.list_points()},
            {
                "pearpal:100",
                "pearpal:101",
                "pearpal:102",
                "pearpal:201",
            },
        )

        status = provider.authenticate(credentials)

        self.assertTrue(status["authenticated"])
        self.assertEqual(status["matched_awarded_star_count"], 1)
        self.assertEqual(status["matched_awarded_dewdrop_count"], 1)
        self.assertEqual(status["matched_awarded_read_count"], 1)
        self.assertEqual(
            [point.id for point in provider.list_points()],
            ["pearpal:201"],
        )
        provider.set_hide_awarded(False)
        star = provider.get_point_detail("pearpal:100")
        self.assertTrue(star["detail"]["awarded"])
        self.assertFalse(star["detail"]["anonymous"])
        provider.disconnect_user()
        self.assertEqual(len(provider.list_points()), 4)

    def test_switching_region_resets_login_and_reloads_public_points(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        client = FakePearPalClient()
        client.fetch_catalog = Mock(wraps=client.fetch_catalog)
        provider = OfficialPearPalProvider(
            enabled=True,
            client=client,
            background=False,
            user_client=FakePearPalUserClient(),
            auth_background=False,
        )
        provider.list_points()
        provider.authenticate(credentials)

        status = provider.set_region("oversea")

        self.assertEqual(status["region"], "oversea")
        self.assertFalse(status["authenticated"])
        self.assertEqual(
            provider.get_data_status()["points_source"],
            "pearpal-public-idle",
        )
        self.assertEqual(len(provider.list_points()), 4)
        self.assertEqual(client.fetch_catalog.call_count, 12)

    def test_clear_login_information_removes_backend_session(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=FakePearPalUserClient(),
            auth_background=False,
        )
        provider.list_points()
        self.assertTrue(provider.authenticate(credentials)["authenticated"])

        status = provider.clear_login_information()
        self.assertFalse(status["authenticated"])
        self.assertEqual(status["auth_state"], "anonymous")
        self.assertEqual(len(provider.list_points()), 4)

    def test_clear_login_information_invalidates_in_flight_login(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        auth_started = threading.Event()
        release_auth = threading.Event()

        class DelayedPearPalUserClient:
            def fetch_awarded_state(self, received: PearPalCredentials):
                auth_started.set()
                release_auth.wait(timeout=2.0)
                return FakePearPalUserClient().fetch_awarded_state(received)

        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=DelayedPearPalUserClient(),
            auth_background=True,
        )

        provider.authenticate(credentials)
        self.assertTrue(auth_started.wait(timeout=1.0))
        provider.clear_login_information()
        release_auth.set()
        auth_thread = provider._auth_thread
        if auth_thread is not None:
            auth_thread.join(timeout=2.0)

        status = provider.get_user_status()
        self.assertFalse(status["authenticated"])
        self.assertEqual(status["auth_state"], "anonymous")

    def test_user_state_refresh_does_not_rebuild_all_points(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=FakePearPalUserClient(),
            auth_background=False,
        )
        provider.list_points()
        original_points = provider._points
        original_point_by_id = provider._point_by_id

        provider.authenticate(credentials)
        provider.list_points()
        provider.get_user_status()
        self.assertIs(provider._points, original_points)
        self.assertIs(provider._point_by_id, original_point_by_id)
        self.assertFalse(
            hasattr(provider, "_decorated_points_cache")
        )

        provider.disconnect_user()
        self.assertIs(provider._points, original_points)
        self.assertIs(provider._point_by_id, original_point_by_id)

    def test_auto_refresh_manual_refresh_and_failure_backoff(self) -> None:
        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        user_client = MutablePearPalUserClient()
        clock = [100.0]
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=user_client,
            auth_background=False,
            refresh_background=False,
        )

        with patch(
            "whimbox.map.mask.pearpal_provider.time.monotonic",
            side_effect=lambda: clock[0],
        ):
            provider.list_points()
            login_status = provider.authenticate(credentials)
            self.assertEqual(user_client.calls, 1)
            self.assertEqual(login_status["last_refresh_reason"], "login")

            user_client.awarded_state = PearPalAwardedState(
                star_ids=frozenset(),
                box_ids=frozenset({"201"}),
                dewdrop_ids=frozenset(),
            )
            clock[0] = 106.0
            provider.note_overlay_activity(is_bigmap_open=False)
            provider.note_overlay_activity(is_bigmap_open=True)
            self.assertEqual(user_client.calls, 2)
            self.assertEqual(
                provider.get_user_status()["last_refresh_reason"],
                "map-open",
            )
            self.assertEqual(
                {point.id for point in provider.list_points()},
                {
                    "pearpal:100",
                    "pearpal:101",
                    "pearpal:102",
                },
            )

            clock[0] = 137.0
            provider.note_overlay_activity(is_bigmap_open=True)
            self.assertEqual(user_client.calls, 3)
            self.assertEqual(
                provider.get_user_status()["last_refresh_reason"],
                "periodic",
            )

            user_client.error = RuntimeError("temporary API error")
            failed_status = provider.refresh_user_state()
            self.assertEqual(user_client.calls, 4)
            self.assertEqual(failed_status["refresh_failure_count"], 1)
            self.assertIn("temporary API error", failed_status["refresh_error"])
            self.assertAlmostEqual(
                failed_status["next_refresh_in_seconds"],
                5.0,
            )
            self.assertTrue(
                provider.get_point_detail("pearpal:201")["detail"]["awarded"]
            )

            clock[0] = 138.0
            provider.note_overlay_activity(is_bigmap_open=True)
            self.assertEqual(user_client.calls, 4)

            user_client.error = None
            clock[0] = 142.0
            provider.note_overlay_activity(is_bigmap_open=True)
            retry_status = provider.get_user_status()
            self.assertEqual(user_client.calls, 5)
            self.assertEqual(retry_status["last_refresh_reason"], "retry")
            self.assertEqual(retry_status["refresh_error"], "")

    def test_session_expiry_triggers_keepalive_then_error_and_overlay_hint(self) -> None:
        from whimbox.map.mask.minimap_tracker import MiniMapTrackingSnapshot
        from whimbox.map.mask.pearpal_auth import PearPalAuthError, decode_user_info

        credentials = PearPalCredentials(
            token="abcDEF0123456789",
            openid="12405094",
        )
        renewed_credentials = PearPalCredentials(
            token="renewedXYZ01234567",
            openid="12405094",
        )
        user_client = MutablePearPalUserClient()
        provider = OfficialPearPalProvider(
            enabled=True,
            client=FakePearPalClient(),
            background=False,
            user_client=user_client,
            auth_background=False,
            refresh_background=False,
        )
        provider.authenticate(credentials)

        with self.assertRaises(PearPalAuthError) as expired_ctx:
            decode_user_info({"code": 401, "info": "token expired"})
        user_client.error = expired_ctx.exception

        first_expired = provider.refresh_user_state()
        self.assertTrue(first_expired["needs_keepalive"])
        self.assertEqual(first_expired["auth_failure_count"], 1)
        self.assertEqual(
            provider.get_overlay_error_hint(),
            "美鸭梨登录已过期，正在自动续签…",
        )

        # Verify MapMaskService._build_state surfaces PearPal error hint on overlay
        service = MapMaskService()
        service.provider = provider
        service.official_provider = provider
        service.bigmap_state_provider = Mock()
        service.bigmap_state_provider.detect.return_value = BigMapDetectionState(
            is_bigmap_open=False,
            raw_is_bigmap_open=False,
            detection_mode="auto",
            detection_source="test",
            detection_confidence=0.65,
            detection_error="",
            last_detection_time="",
            last_successful_detection_time="",
            detection_duration_ms=0.0,
            is_main_world_open=True,
        )
        service.viewport_provider = Mock()
        service.viewport_provider.get_mode.return_value = "sample"
        service.viewport_provider.get_viewport.return_value = ViewportResult(
            viewport=None,
            mode="sample",
            source="none",
        )
        service.minimap_tracker = Mock()
        service.minimap_tracker.snapshot.return_value = MiniMapTrackingSnapshot(
            status="tracking",
            is_main_world_open=True,
            map_name="miraland",
            position_x=1000.0,
            position_y=1000.0,
            confidence=0.8,
            local_confidence=0.2,
            failure_count=0,
            hint="",
            viewport=viewport(),
            screen_width=1920,
            screen_height=1080,
        )
        state, _, _, _ = service._build_state()
        self.assertEqual(state.overlay_hint, "美鸭梨登录已过期，正在自动续签…")

        # Silent keep-alive renewal clears keep-alive and hint
        user_client.error = None
        renewed_status = provider.authenticate(renewed_credentials, silent=True)
        self.assertFalse(renewed_status["needs_keepalive"])
        self.assertEqual(renewed_status["auth_failure_count"], 0)
        self.assertEqual(renewed_status["auth_state"], "authenticated")
        self.assertEqual(renewed_status["last_refresh_reason"], "keepalive")
        self.assertEqual(provider.get_overlay_error_hint(), "")

        # 2 consecutive session expiries escalate to error state
        user_client.error = expired_ctx.exception
        provider.refresh_user_state()
        second_expired = provider.refresh_user_state()
        self.assertFalse(second_expired["needs_keepalive"])
        self.assertEqual(second_expired["auth_state"], "error")
        self.assertEqual(
            provider.get_overlay_error_hint(),
            "美鸭梨登录已过期，请在奇想盒中重新登录",
        )

        # Transient error does not trigger keep-alive but surfaces sync warning
        user_client.error = None
        provider.authenticate(renewed_credentials, silent=True)
        user_client.error = RuntimeError("network timeout")
        transient = provider.refresh_user_state()
        self.assertFalse(transient["needs_keepalive"])
        self.assertEqual(
            provider.get_overlay_error_hint(),
            "美鸭梨收集进度同步失败，稍后自动重试",
        )


class CoordinateProjectionTests(unittest.TestCase):
    def test_png_point_projects_to_expected_screen_coordinate(self) -> None:
        point = MapMaskPoint.from_dict(POINT)
        visible = point_to_visible(point, viewport())
        self.assertIsNotNone(visible)
        assert visible is not None
        self.assertAlmostEqual(visible.screen_x, 1002.0, delta=0.2)
        self.assertAlmostEqual(visible.screen_y, 575.1, delta=0.2)


class BigMapMatchGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        provider = HybridAutoCenterViewportProvider.__new__(
            HybridAutoCenterViewportProvider
        )
        provider._confidence_threshold = 0.35
        provider._global_match_min_margin = 0.02
        provider._global_selected_top1_max_distance = 800.0
        provider._expected_center = None
        provider._expected_center_max_distance = 3000.0
        provider._reject_far_expected_center = False
        self.provider = provider

    def analysis(
        self,
        *,
        selected_confidence: float = 0.6,
        margin: float = 0.1,
        selected_to_top1_distance: float = 0.0,
    ) -> BigMapMatchAnalysis:
        empty = np.zeros((2, 2), dtype=np.float32)
        return BigMapMatchAnalysis(
            map_name="miraland",
            asset_name="test",
            asset_path="",
            input_shape=(1080, 1920, 4),
            preprocessed_shape=(86, 153),
            asset_shape=(2048, 2048),
            result_shape=(1963, 1896),
            resize_scale=0.079625,
            input_mean=100.0,
            input_std=20.0,
            input_min=0.0,
            input_max=255.0,
            selected_center=(1000.0, 1000.0),
            selected_confidence=selected_confidence,
            selected_local_score=0.05,
            raw_top1_confidence=0.6,
            raw_top2_confidence=0.6 - margin,
            raw_top1_top2_margin=margin,
            selected_to_raw_top1_distance=selected_to_top1_distance,
            raw_candidates=[],
            local_candidates=[],
            preprocessed=empty,
            result=empty,
            local_maximum=empty,
            asset=empty,
        )

    def test_marks_low_selected_confidence_provisional(self) -> None:
        status, _ = self.provider._classify_global_match(
            self.analysis(selected_confidence=0.2)
        )
        self.assertEqual(status, "matching_provisional")

    def test_marks_small_top1_top2_margin_provisional(self) -> None:
        status, _ = self.provider._classify_global_match(
            self.analysis(margin=0.01)
        )
        self.assertEqual(status, "matching_provisional")

    def test_marks_selected_center_far_from_raw_top1_provisional(self) -> None:
        status, _ = self.provider._classify_global_match(
            self.analysis(selected_to_top1_distance=1000.0)
        )
        self.assertEqual(status, "matching_provisional")


class BigMapStateProviderTests(unittest.TestCase):
    def test_bigmap_page_accepts_keyboard_and_joystick_features(self) -> None:
        from whimbox.ui.page_assets import page_bigmap
        from whimbox.ui.ui_assets import IconUIBigmap, IconUIBigmapJoystick

        self.assertIn(IconUIBigmap, page_bigmap.check_icon_list)
        self.assertIn(IconUIBigmapJoystick, page_bigmap.check_icon_list)

    def test_each_detection_uses_the_current_single_frame_result(self) -> None:
        provider = BigMapStateProvider()
        provider._detect_with_whimbox_page = Mock(side_effect=[True, False])
        provider._detect_region_menu_open = Mock(return_value=False)
        provider._detect_main_world_with_whimbox_page = Mock(return_value=True)

        opened = provider.detect()
        closed = provider.detect()

        self.assertTrue(opened.is_bigmap_open)
        self.assertFalse(opened.is_main_world_open)
        self.assertFalse(closed.is_bigmap_open)
        self.assertTrue(closed.is_main_world_open)
        self.assertEqual(provider._detect_with_whimbox_page.call_count, 2)

    def test_region_menu_open_hides_bigmap_without_marking_main_world(self) -> None:
        provider = BigMapStateProvider()
        provider._detect_with_whimbox_page = Mock(return_value=True)
        provider._detect_region_menu_open = Mock(return_value=True)
        provider._detect_main_world_with_whimbox_page = Mock(return_value=True)

        state = provider.detect()

        self.assertFalse(state.is_bigmap_open)
        self.assertTrue(state.raw_is_bigmap_open)
        self.assertFalse(state.is_main_world_open)
        self.assertEqual(
            state.detection_source,
            "ui.page_assets.page_bigmap:region-menu-open",
        )
        provider._detect_main_world_with_whimbox_page.assert_not_called()

    def test_region_menu_close_icon_matches_16_9_and_16_10(self) -> None:
        import cv2
        from whimbox.interaction.interaction_core import itt
        from whimbox.ui.ui_assets import IconBigMapRegionMenuClose

        asset = cv2.imread(IconBigMapRegionMenuClose.get_img_path())
        self.assertIsNotNone(asset)
        assert asset is not None
        frame_16_9 = asset.copy()
        frame_16_10 = np.zeros((1200, 1920, 3), dtype=np.uint8)
        frame_16_10[:200, -300:] = asset[:200, -300:]
        blank = np.zeros((1080, 1920, 3), dtype=np.uint8)

        self.assertTrue(itt.get_img_existence(IconBigMapRegionMenuClose, cap=frame_16_9))
        self.assertTrue(itt.get_img_existence(IconBigMapRegionMenuClose, cap=frame_16_10))
        self.assertFalse(itt.get_img_existence(IconBigMapRegionMenuClose, cap=blank))


class FakeMiniMapDetector:
    def __init__(self) -> None:
        self.position = (0.0, 0.0)
        self.map_name = ""
        self.pos_change_timer = Mock()
        self.candidate = np.array([1001.0, 2002.0])
        self.confidence = 0.45
        self.local_confidence = 0.08
        self.verify_result = True

    def init_position(self, position) -> None:
        self.position = position

    def _get_minimap(self, image, radius):
        return image

    def _predict_position(self, image, scale):
        return self.confidence, self.local_confidence, self.candidate

    def verify_position(self, position) -> bool:
        return self.verify_result


class MiniMapPositionTrackerTests(unittest.TestCase):
    def test_bigmap_seed_initializes_local_tracking_viewport(self) -> None:
        detector = FakeMiniMapDetector()
        tracker = MiniMapPositionTracker(detector=detector)

        self.assertTrue(tracker.initialize((1000.0, 2000.0), "miraland"))
        snapshot = tracker.snapshot(
            is_main_world_open=True,
            screen_width=1920,
            screen_height=1080,
        )

        self.assertEqual(snapshot.status, "tracking")
        self.assertEqual((snapshot.position_x, snapshot.position_y), (1000.0, 2000.0))
        self.assertIsNotNone(snapshot.viewport)
        assert snapshot.viewport is not None
        self.assertEqual(
            (snapshot.viewport.screen_left, snapshot.viewport.screen_top),
            (79, 20),
        )
        self.assertEqual(
            (snapshot.viewport.screen_width, snapshot.viewport.screen_height),
            (204, 204),
        )

    def test_continuous_low_confidence_marks_tracking_lost_after_timeout(self) -> None:
        detector = FakeMiniMapDetector()
        detector.confidence = 0.1
        tracker = MiniMapPositionTracker(detector=detector)
        tracker.initialize((1000.0, 2000.0), "miraland")

        with patch("whimbox.map.mask.minimap_tracker.rgb2luma", side_effect=lambda image: image):
            for _ in range(5):
                tracker._last_update_monotonic = 0.0
                snapshot = tracker.update(
                    np.zeros((200, 200), dtype=np.uint8),
                    is_main_world_open=True,
                )
            self.assertEqual(snapshot.status, "tracking")

            assert tracker._failure_started_monotonic is not None
            tracker._failure_started_monotonic -= 5.0
            tracker._last_update_monotonic = 0.0
            snapshot = tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )

        self.assertEqual(snapshot.status, "lost")
        self.assertIn("打开大地图", snapshot.hint)
        self.assertIsNone(snapshot.viewport)

    def test_main_world_reentry_requires_three_high_confidence_matches(self) -> None:
        detector = FakeMiniMapDetector()
        tracker = MiniMapPositionTracker(detector=detector)
        tracker.initialize((1000.0, 2000.0), "miraland")

        with patch("whimbox.map.mask.minimap_tracker.rgb2luma", side_effect=lambda image: image):
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=False,
            )
            assert tracker._main_world_hidden_since is not None
            tracker._main_world_hidden_since -= 0.3

            for expected_status in ("revalidating", "revalidating", "tracking"):
                tracker._last_update_monotonic = 0.0
                snapshot = tracker.update(
                    np.zeros((200, 200), dtype=np.uint8),
                    is_main_world_open=True,
                )
                self.assertEqual(snapshot.status, expected_status)

        self.assertIsNotNone(snapshot.viewport)

    def test_main_world_reentry_low_confidence_marks_tracking_lost(self) -> None:
        detector = FakeMiniMapDetector()
        tracker = MiniMapPositionTracker(detector=detector)
        tracker.initialize((1000.0, 2000.0), "miraland")

        with patch("whimbox.map.mask.minimap_tracker.rgb2luma", side_effect=lambda image: image):
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=False,
            )
            assert tracker._main_world_hidden_since is not None
            tracker._main_world_hidden_since -= 0.3
            detector.confidence = 0.2
            tracker._last_update_monotonic = 0.0
            snapshot = tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )
            self.assertEqual(snapshot.status, "revalidating")
            self.assertIsNone(snapshot.viewport)

            assert tracker._revalidation_started_monotonic is not None
            tracker._revalidation_started_monotonic -= 2.0
            tracker._last_update_monotonic = 0.0
            snapshot = tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )

        self.assertEqual(snapshot.status, "lost")
        self.assertIn("打开大地图", snapshot.hint)
        self.assertIsNone(snapshot.viewport)

    def test_short_main_world_detection_gap_does_not_trigger_revalidation(self) -> None:
        detector = FakeMiniMapDetector()
        tracker = MiniMapPositionTracker(detector=detector)
        tracker.initialize((1000.0, 2000.0), "miraland")

        with patch("whimbox.map.mask.minimap_tracker.rgb2luma", side_effect=lambda image: image):
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )
            tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=False,
            )
            tracker._last_update_monotonic = 0.0
            snapshot = tracker.update(
                np.zeros((200, 200), dtype=np.uint8),
                is_main_world_open=True,
            )

        self.assertEqual(snapshot.status, "tracking")
        self.assertIsNotNone(snapshot.viewport)


class MiniMapCoordinateTests(unittest.TestCase):
    def test_minimap_projection_filters_rectangular_corners(self) -> None:
        detector = FakeMiniMapDetector()
        tracker = MiniMapPositionTracker(detector=detector)
        tracker.initialize((1000.0, 2000.0), "miraland")
        snapshot = tracker.snapshot(
            is_main_world_open=True,
            screen_width=1920,
            screen_height=1080,
        )
        assert snapshot.viewport is not None
        center_point = MapMaskPoint(
            id="center",
            label_id="test",
            name="center",
            map_name="miraland",
            image_x=1000.0,
            image_y=2000.0,
        )
        corner_point = MapMaskPoint(
            id="corner",
            label_id="test",
            name="corner",
            map_name="miraland",
            image_x=snapshot.viewport.image_left,
            image_y=snapshot.viewport.image_top,
        )

        center = point_to_visible_in_circle(center_point, snapshot.viewport)
        corner = point_to_visible_in_circle(corner_point, snapshot.viewport)

        self.assertIsNotNone(center)
        assert center is not None
        self.assertEqual((center.screen_x, center.screen_y), (181.0, 122.0))
        self.assertIsNone(corner)


class GameWindowStateRpcTests(unittest.TestCase):
    def test_returns_physical_client_bounds_for_electron_dip_conversion(self) -> None:
        with (
            patch.object(HANDLE_OBJ, "is_alive", return_value=True),
            patch.object(
                HANDLE_OBJ,
                "get_window_rect",
                return_value=(2400, 180, 1920, 1080),
            ),
            patch.object(HANDLE_OBJ, "get_window_scale_factor", return_value=1.5),
            patch.object(HANDLE_OBJ, "is_foreground", return_value=True),
            patch.object(HANDLE_OBJ, "is_minimized", return_value=False),
        ):
            result = handle_map_mask_method("map_mask.get_game_window_state", {})

        self.assertEqual(result["coordinateSpace"], "physical")
        self.assertEqual(
            (result["x"], result["y"], result["width"], result["height"]),
            (2400, 180, 1920, 1080),
        )
        self.assertEqual(result["dpi"], 144)
        self.assertEqual(result["dpiScale"], 1.5)


class AutomaticViewportTrackingTests(unittest.TestCase):
    def test_reacquire_pending_does_not_request_region_ocr(self) -> None:
        pending = ViewportResult(
            viewport=None,
            mode="hybrid-auto-center",
            source="reacquire-pending",
            zoom_status="supported",
            zoom_level="third",
            matching_status="matching_accepted",
        )

        self.assertFalse(_viewport_match_needs_region_ocr(pending))

    def test_real_map_match_failures_request_region_ocr(self) -> None:
        low_confidence = ViewportResult(
            viewport=None,
            mode="hybrid-auto-center",
            source="matching-rejected",
            zoom_status="supported",
            zoom_level="third",
            matching_status="matching_failed",
        )
        wrong_zoom_icons = ViewportResult(
            viewport=None,
            mode="hybrid-auto-center",
            source="unsupported-bigmap-zoom",
            zoom_status="unsupported",
        )

        self.assertTrue(_viewport_match_needs_region_ocr(low_confidence))
        self.assertTrue(_viewport_match_needs_region_ocr(wrong_zoom_icons))

    def test_low_confidence_log_is_emitted_once_until_recovery(self) -> None:
        provider = HybridAutoCenterViewportProvider(Mock())
        with patch(
            "whimbox.map.mask.auto_viewport_provider.logger.warning"
        ) as warning:
            provider._log_low_confidence_if_needed(
                0.2,
                selected_match_source="global-top1",
                local_confidence=None,
                global_confidence=0.2,
            )
            provider._log_low_confidence_if_needed(
                0.1,
                selected_match_source="global-top1",
                local_confidence=None,
                global_confidence=0.1,
            )
            provider._log_low_confidence_if_needed(
                0.5,
                selected_match_source="local",
                local_confidence=0.5,
                global_confidence=None,
            )
            provider._log_low_confidence_if_needed(
                0.29,
                selected_match_source="local",
                local_confidence=0.29,
                global_confidence=None,
            )

        self.assertEqual(warning.call_count, 2)
        self.assertIn("confidence=0.200", warning.call_args_list[0].args[0])
        self.assertIn("threshold=0.300", warning.call_args_list[0].args[0])

    def test_unsupported_zoom_is_not_replaced_by_manual_fallback(self) -> None:
        provider = MapMaskViewportProvider()
        unsupported = ViewportResult(
            viewport=None,
            mode="hybrid-auto-center",
            source="unsupported-bigmap-zoom",
            zoom_status="unsupported",
            overlay_hint="请使用左下角缩放按钮",
        )
        provider.hybrid_provider = Mock()
        provider.hybrid_provider.get_viewport.return_value = unsupported

        result = provider.get_viewport(mode="hybrid-auto-center")

        self.assertIs(result, unsupported)
        self.assertIsNone(result.viewport)
        self.assertEqual(result.zoom_status, "unsupported")
        self.assertEqual(result.overlay_hint, "请使用左下角缩放按钮")

    def test_unsupported_zoom_hint_is_debounced(self) -> None:
        provider = HybridAutoCenterViewportProvider(Mock())
        provider._zoom_detection = _ZoomDetection(
            status="unsupported",
            level="",
            reference_scale=None,
            confidence=0.0,
            hint="当前地图缩放过小，请使用左下角缩放按钮放大地图",
        )

        with patch(
            "whimbox.map.mask.auto_viewport_provider.time.monotonic",
            return_value=10.0,
        ) as monotonic:
            first = provider._debounced_unsupported_zoom_hint("miraland")
            monotonic.return_value = 10.2
            second = provider._debounced_unsupported_zoom_hint("miraland")
            monotonic.return_value = 10.31
            third = provider._debounced_unsupported_zoom_hint("miraland")

        self.assertEqual(first, "")
        self.assertEqual(second, "")
        self.assertIn("缩放过小", third)

    def test_matching_failure_hint_is_debounced_per_zoom_level(self) -> None:
        provider = HybridAutoCenterViewportProvider(Mock())
        provider._zoom_detection = _ZoomDetection(
            status="supported",
            level="second",
            reference_scale=2.784,
            confidence=1.0,
        )

        with patch(
            "whimbox.map.mask.auto_viewport_provider.time.monotonic",
            return_value=20.0,
        ) as monotonic:
            first = provider._debounced_matching_failure_hint("miraland")
            monotonic.return_value = 20.2
            second = provider._debounced_matching_failure_hint("miraland")
            monotonic.return_value = 20.31
            third = provider._debounced_matching_failure_hint("miraland")
            provider._zoom_detection = _ZoomDetection(
                status="supported",
                level="third",
                reference_scale=1.162,
                confidence=1.0,
            )
            after_zoom_change = provider._debounced_matching_failure_hint(
                "miraland"
            )

        self.assertEqual(first, "")
        self.assertEqual(second, "")
        self.assertIn("暂时无法定位地图", third)
        self.assertEqual(after_zoom_change, "")

    def test_miraland_zoom_profiles_use_measured_anchor_scales(self) -> None:
        self.assertAlmostEqual(
            _zoom_scale_for_level("miraland", "second"),
            2.784,
        )
        self.assertAlmostEqual(
            _zoom_scale_for_level("miraland", "third"),
            1.162,
        )
        self.assertAlmostEqual(_zoom_scale_for_level("miraland", "max"), 0.637)

    def test_wanxiang_zoom_profiles_use_measured_anchor_scales(self) -> None:
        self.assertAlmostEqual(_zoom_scale_for_level("wanxiang", "first"), 1.41)
        self.assertAlmostEqual(_zoom_scale_for_level("wanxiang", "second"), 0.91)
        self.assertAlmostEqual(_zoom_scale_for_level("wanxiang", "third"), 0.621)

    def test_joystick_zoom_features_select_all_supported_levels(self) -> None:
        keyboard_icons = {
            "IconBigMapMaxScale": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScale": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScale": Mock(cap_posi=None, threshold=0.9),
        }
        joystick_icons = {
            "IconBigMapMaxScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
        }
        image = np.zeros((1080, 1920, 4), dtype=np.uint8)

        with (
            patch.multiple(
                "whimbox.ui.ui_assets",
                **keyboard_icons,
                **joystick_icons,
            ),
            patch(
                "whimbox.map.mask.auto_viewport_provider.crop",
                return_value=image,
            ),
            patch(
                "whimbox.interaction.interaction_core.itt.get_img_existence"
            ) as get_img_existence,
        ):
            for level, icon_name in (
                ("max", "IconBigMapMaxScaleJoyStick"),
                ("third", "IconBigMapThirdScaleJoyStick"),
                ("second", "IconBigMapSecondScaleJoyStick"),
            ):
                with self.subTest(level=level):
                    target = joystick_icons[icon_name]
                    get_img_existence.side_effect = (
                        lambda icon, **_kwargs: 0.95 if icon is target else 0.0
                    )
                    detection = HybridAutoCenterViewportProvider(
                        Mock()
                    )._detect_zoom_level(image, "miraland")

                    self.assertEqual(detection.status, "supported")
                    self.assertEqual(detection.level, level)
                    self.assertAlmostEqual(
                        detection.reference_scale,
                        _zoom_scale_for_level("miraland", level),
                    )

    def test_wanxiang_zoom_features_select_all_supported_levels(self) -> None:
        keyboard_icons = {
            "IconBigMapFirstScale2": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScale2": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScale2": Mock(cap_posi=None, threshold=0.9),
        }
        joystick_icons = {
            "IconBigMapFirstScale2JoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScale2JoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScale2JoyStick": Mock(cap_posi=None, threshold=0.9),
        }
        image = np.zeros((1080, 1920, 4), dtype=np.uint8)

        with (
            patch.multiple(
                "whimbox.ui.ui_assets",
                **keyboard_icons,
                **joystick_icons,
            ),
            patch(
                "whimbox.map.mask.auto_viewport_provider.crop",
                return_value=image,
            ),
            patch(
                "whimbox.interaction.interaction_core.itt.get_img_existence"
            ) as get_img_existence,
        ):
            for level, icon_name in (
                ("first", "IconBigMapFirstScale2JoyStick"),
                ("second", "IconBigMapSecondScale2JoyStick"),
                ("third", "IconBigMapThirdScale2JoyStick"),
            ):
                with self.subTest(level=level):
                    target = joystick_icons[icon_name]
                    get_img_existence.side_effect = (
                        lambda icon, **_kwargs: 0.95 if icon is target else 0.0
                    )
                    detection = HybridAutoCenterViewportProvider(
                        Mock()
                    )._detect_zoom_level(image, "wanxiang")

                    self.assertEqual(detection.status, "supported")
                    self.assertEqual(detection.level, level)
                    self.assertAlmostEqual(
                        detection.reference_scale,
                        _zoom_scale_for_level("wanxiang", level),
                    )

    def test_stable_zoom_only_rechecks_last_matching_feature(self) -> None:
        keyboard_icons = {
            "IconBigMapMaxScale": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScale": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScale": Mock(cap_posi=None, threshold=0.9),
        }
        joystick_icons = {
            "IconBigMapMaxScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapThirdScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
            "IconBigMapSecondScaleJoyStick": Mock(cap_posi=None, threshold=0.9),
        }
        target = joystick_icons["IconBigMapThirdScaleJoyStick"]
        image = np.zeros((1080, 1920, 4), dtype=np.uint8)
        provider = HybridAutoCenterViewportProvider(Mock())

        with (
            patch.multiple(
                "whimbox.ui.ui_assets",
                **keyboard_icons,
                **joystick_icons,
            ),
            patch(
                "whimbox.map.mask.auto_viewport_provider.crop",
                return_value=image,
            ),
            patch(
                "whimbox.interaction.interaction_core.itt.get_img_existence",
                side_effect=lambda icon, **_kwargs: 0.95 if icon is target else 0.0,
            ) as get_img_existence,
        ):
            first = provider._detect_zoom_level(image, "miraland")
            first_call_count = get_img_existence.call_count
            second = provider._detect_zoom_level(image, "miraland")
            second_call_count = get_img_existence.call_count - first_call_count

        self.assertEqual(first.level, "third")
        self.assertEqual(second.level, "third")
        self.assertGreater(first_call_count, 1)
        self.assertEqual(second_call_count, 1)

    def test_hybrid_auto_center_is_the_default_mode(self) -> None:
        with patch.dict(
            os.environ,
            {"WHIMBOX_MAP_MASK_VIEWPORT_MODE": ""},
            clear=False,
        ):
            self.assertEqual(_resolve_viewport_mode(), "hybrid-auto-center")

    def test_motion_detection_only_reports_current_frame_change(self) -> None:
        manual_provider = Mock()
        provider = HybridAutoCenterViewportProvider(manual_provider)
        still = np.zeros((180, 320), dtype=np.uint8)
        moved = np.full((180, 320), 255, dtype=np.uint8)

        initial = provider._detect_motion(still)
        moving = provider._detect_motion(moved)
        stable = provider._detect_motion(moved)

        self.assertEqual(initial, (None, False))
        self.assertTrue(moving[1])
        self.assertFalse(stable[1])

    def test_dragged_map_center_moves_projected_point(self) -> None:
        manual_provider = Mock()
        manual_provider.get_viewport.return_value = ViewportResult(
            viewport=None,
            mode="manual-calibration",
            source="manual-calibration",
            calibration_error="calibration file not found",
        )
        provider = HybridAutoCenterViewportProvider(manual_provider)
        provider._smoothing_mode = "jitter-only"
        provider._capture_game = Mock(
            return_value=np.zeros((1080, 1920, 4), dtype=np.uint8)
        )
        provider._sift_matchers["miraland"] = Mock()
        provider._sift_matchers["miraland"].locate.side_effect = [
            ((16000.0, 14000.0), 0.637, {"search": "zoom_detail", "confidence": 0.8}),
            ((16100.0, 14000.0), 0.637, {"search": "terrain_local", "confidence": 0.85}),
            ((16100.0, 14000.0), 0.637, {"search": "terrain_local", "confidence": 0.85}),
        ]
        provider._detect_motion = Mock(
            side_effect=[
                (0.0, False),
                (20.0, True),
                (0.0, False),
            ]
        )

        first = provider.get_viewport()
        during_drag = provider.get_viewport()
        second = provider.get_viewport()
        self.assertEqual(provider._sift_matchers["miraland"].locate.call_count, 3)
        self.assertIsNotNone(first.viewport)
        self.assertIsNotNone(during_drag.viewport)
        self.assertIsNotNone(second.viewport)
        assert first.viewport is not None
        assert during_drag.viewport is not None
        assert second.viewport is not None
        self.assertNotEqual(during_drag.viewport, first.viewport)
        self.assertEqual(during_drag.center_x, 16100.0)
        self.assertEqual(during_drag.center_y, 14000.0)
        self.assertTrue(during_drag.motion_unstable)
        self.assertEqual(second.center_x, 16100.0)
        self.assertEqual(second.center_y, 14000.0)

        point = MapMaskPoint.from_dict(
            {
                **POINT,
                "image_x": 16100.0,
                "image_y": 14000.0,
            }
        )
        first_visible = point_to_visible(point, first.viewport)
        during_drag_visible = point_to_visible(point, during_drag.viewport)
        self.assertIsNotNone(first_visible)
        self.assertIsNotNone(during_drag_visible)
        assert first_visible is not None
        assert during_drag_visible is not None
        self.assertLess(during_drag_visible.screen_x, first_visible.screen_x)
        self.assertAlmostEqual(during_drag_visible.screen_y, first_visible.screen_y)


class DetectionWorkerLifecycleTests(unittest.TestCase):
    def test_minimap_calibration_only_runs_when_tracking_needs_it(self) -> None:
        service = MapMaskService()
        service.minimap_tracker = MiniMapPositionTracker(
            detector=FakeMiniMapDetector()
        )
        opened = BigMapDetectionState(
            is_bigmap_open=True,
            raw_is_bigmap_open=True,
            detection_mode="auto",
            detection_source="test",
            detection_confidence=1.0,
            detection_error="",
            last_detection_time="",
            last_successful_detection_time="",
            detection_duration_ms=0.0,
        )
        closed = BigMapDetectionState(
            is_bigmap_open=False,
            raw_is_bigmap_open=False,
            detection_mode="auto",
            detection_source="test",
            detection_confidence=1.0,
            detection_error="",
            last_detection_time="",
            last_successful_detection_time="",
            detection_duration_ms=0.0,
            is_main_world_open=True,
        )

        service._update_minimap_calibration_attempt(opened)
        self.assertTrue(service._minimap_calibration_active)
        service._try_calibrate_minimap(
            ViewportResult(
                viewport=viewport(),
                mode="hybrid-auto-center",
                source="hybrid-auto-center",
                detection_confidence=0.5,
                matching_status="matching_accepted",
            )
        )
        self.assertEqual(service.minimap_tracker.status, "tracking")
        self.assertFalse(service._minimap_calibration_active)

        service._update_minimap_calibration_attempt(closed)
        service._update_minimap_calibration_attempt(opened)
        self.assertFalse(service._minimap_calibration_active)

    def test_wheel_blocking_requires_fresh_bigmap_and_game_foreground(self) -> None:
        service = MapMaskService()
        service.enabled = True
        service._wheel_bigmap_open = True
        service._wheel_bigmap_detection_monotonic = time.monotonic()

        with patch.object(HANDLE_OBJ, "is_foreground", return_value=True):
            self.assertFalse(service._should_block_mouse_wheel())

    def test_enable_is_rejected_while_foreground_task_is_running(self) -> None:
        service = MapMaskService()
        service.enabled = False

        with patch(
            "whimbox.map.mask.service.has_foreground_task",
            return_value=True,
        ):
            state = service.set_enabled(True)

        self.assertFalse(service.enabled)
        self.assertFalse(state["enabled"])

    def test_blocked_wheel_hint_expires(self) -> None:
        service = MapMaskService()
        service._note_mouse_wheel_blocked()
        self.assertIn("不支持滚轮缩放", service._wheel_overlay_hint())

        service._last_blocked_wheel_monotonic = time.monotonic() - 3.0
        self.assertEqual(service._wheel_overlay_hint(), "")

    def test_visible_points_request_starts_worker_and_disable_stops_it(self) -> None:
        service = MapMaskService()
        service.provider = service.local_provider
        service.fallback_provider = service.local_provider
        service.enabled = True
        service.bigmap_state_provider.detect = Mock(
            return_value=BigMapDetectionState(
                is_bigmap_open=True,
                raw_is_bigmap_open=True,
                detection_mode="auto",
                detection_source="test",
                detection_confidence=1.0,
                detection_error="",
                last_detection_time="",
                last_successful_detection_time="",
                detection_duration_ms=0.0,
            )
        )
        service.viewport_provider.get_mode = Mock(return_value="hybrid-auto-center")
        service.viewport_provider.get_viewport = Mock(
            return_value=ViewportResult(
                viewport=viewport(),
                mode="hybrid-auto-center",
                source="test-worker",
                center_x=1500.0,
                center_y=2500.0,
            )
        )

        self.assertIsNone(service._detection_thread)
        self.assertIsNone(service._get_detection_snapshot())

        service.get_visible_points()
        deadline = time.monotonic() + 1.0
        while service._get_detection_snapshot() is None and time.monotonic() < deadline:
            time.sleep(0.01)

        snapshot = service._get_detection_snapshot()
        self.assertIsNotNone(snapshot)
        worker = service._detection_thread
        self.assertIsNotNone(worker)
        assert worker is not None
        self.assertTrue(worker.is_alive())

        service.set_enabled(False)
        worker.join(timeout=1.0)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(service._get_detection_snapshot())

    def test_worker_exits_after_request_timeout_and_restarts_on_next_request(self) -> None:
        service = MapMaskService()
        service.provider = service.local_provider
        service.fallback_provider = service.local_provider
        service.enabled = True
        service.bigmap_state_provider.detect = Mock(
            return_value=BigMapDetectionState(
                is_bigmap_open=False,
                raw_is_bigmap_open=False,
                detection_mode="auto",
                detection_source="test",
                detection_confidence=1.0,
                detection_error="",
                last_detection_time="",
                last_successful_detection_time="",
                detection_duration_ms=0.0,
            )
        )

        with patch(
            "whimbox.map.mask.service._DETECTION_WORKER_IDLE_SECONDS",
            0.05,
        ):
            service.get_visible_points()
            worker = service._detection_thread
            self.assertIsNotNone(worker)
            assert worker is not None
            worker.join(timeout=1.0)
            self.assertFalse(worker.is_alive())
            self.assertIsNone(service._detection_thread)
            self.assertIsNone(service._get_detection_snapshot())

            service.get_visible_points()
            restarted_worker = service._detection_thread
            self.assertIsNotNone(restarted_worker)
            assert restarted_worker is not None
            self.assertIsNot(restarted_worker, worker)
            self.assertTrue(restarted_worker.is_alive())

            service.set_enabled(False)
            restarted_worker.join(timeout=1.0)
            self.assertFalse(restarted_worker.is_alive())


class VisiblePointsTests(unittest.TestCase):
    def test_candidate_points_are_prefiltered_by_viewport_x_range(self) -> None:
        service = MapMaskService()
        active_viewport = viewport()
        points = tuple(
            sorted(
                (
                    MapMaskPoint(
                        id="left",
                        label_id="test",
                        name="Left",
                        map_name="miraland",
                        image_x=active_viewport.image_left - 1,
                        image_y=active_viewport.image_top,
                        provider="test",
                    ),
                    MapMaskPoint(
                        id="inside",
                        label_id="test",
                        name="Inside",
                        map_name="miraland",
                        image_x=active_viewport.image_left + 1,
                        image_y=active_viewport.image_top,
                        provider="test",
                    ),
                    MapMaskPoint(
                        id="right",
                        label_id="test",
                        name="Right",
                        map_name="miraland",
                        image_x=(
                            active_viewport.image_left
                            + active_viewport.image_width
                            + 1
                        ),
                        image_y=active_viewport.image_top,
                        provider="test",
                    ),
                ),
                key=lambda point: point.image_x,
            )
        )
        key = ("test",)
        service._candidate_points_cache_key = key
        service._candidate_points_cache = points
        service._candidate_point_x_values = tuple(
            point.image_x for point in points
        )

        visible_candidates = service._get_points_in_viewport_bounds(
            key=key,
            viewport=active_viewport,
            fallback_points=points,
        )

        self.assertEqual(
            [point.id for point in visible_candidates],
            ["inside"],
        )

    def test_enabled_label_is_visible_and_disabled_label_is_hidden(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            points_path = Path(directory) / "points.local.json"
            points_path.write_text(
                json.dumps([POINT], ensure_ascii=False),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"WHIMBOX_MAP_MASK_LOCAL_POINTS": str(points_path)},
                clear=False,
            ):
                provider = LocalJsonProvider()
                service = MapMaskService()
                service.provider = provider
                service.fallback_provider = provider
                service.bigmap_state_provider.detect = Mock(
                    return_value=BigMapDetectionState(
                        is_bigmap_open=True,
                        raw_is_bigmap_open=True,
                        detection_mode="auto",
                        detection_source="test",
                        detection_confidence=1.0,
                        detection_error="",
                        last_detection_time="",
                        last_successful_detection_time="",
                        detection_duration_ms=0.0,
                    )
                )
                with patch.object(
                    provider,
                    "list_points",
                    wraps=provider.list_points,
                ) as list_points:
                    enabled = service.get_visible_points(
                        viewport=viewport(),
                        label_ids=["pearpal_10"],
                    )
                    repeated = service.get_visible_points(
                        viewport=viewport(),
                        label_ids=["pearpal_10"],
                    )
                    disabled = service.get_visible_points(
                        viewport=viewport(),
                        label_ids=[],
                    )

        self.assertEqual(
            [point["id"] for point in enabled["points"]],
            ["pearpal_test"],
        )
        self.assertEqual(repeated["points"], enabled["points"])
        self.assertEqual(disabled["points"], [])
        self.assertEqual(list_points.call_count, 2)


class MultiMapExtensionTests(unittest.TestCase):
    def test_region_detector_recognizes_cicia_wanxiang_and_islands(self) -> None:
        cases = [
            ("西西亚", "miraland"),
            ("珀索德菈湾", "miraland"),
            ("彩靥城", "wanxiang"),
            ("花焰群岛", "firework"),
            ("无忧岛", "serenity"),
            ("丹青屿", "danqing"),
        ]
        for text, expected_map in cases:
            with self.subTest(text=text):
                detector = BigMapRegionDetector()
                with patch(
                    "whimbox.map.mask.region_detector._ocr_region_name",
                    return_value=text,
                ):
                    map_name, _ = detector.update(
                        np.zeros((10, 10, 3), dtype=np.uint8),
                        is_bigmap_open=True,
                    )
                self.assertEqual(map_name, expected_map)

    def test_pearpal_provider_loads_cicia_stage_and_islands(self) -> None:
        class MultiWorldClient(FakePearPalClient):
            def fetch_catalog(self, world_id: str):
                if str(world_id) == "12000043":
                    raise RuntimeError("stage catalog unavailable")
                return super().fetch_catalog(world_id)

            def fetch_spawners(self, world_id: str):
                wid = str(world_id)
                if wid == "1":
                    return super().fetch_spawners(world_id)
                by_world = {
                    "12000043": [
                        {"id": 500, "world_id": 12000043, "catalog": 11, "x": 1000, "y": 2000, "description": "艺术馆奇想星"},
                        {"id": 501, "world_id": 12000043, "catalog": 15, "x": 1100, "y": 2100},
                    ],
                    "4020034": [
                        {"id": 600, "world_id": 4020034, "catalog": 244, "x": 2000, "y": 3000},
                    ],
                    "10000001": [
                        {"id": 700, "world_id": 10000001, "catalog": 132, "x": 3000, "y": 4000},
                    ],
                    "10000002": [
                        {"id": 800, "world_id": 10000002, "catalog": 146, "x": 4000, "y": 5000},
                    ],
                    "10000010": [
                        {"id": 900, "world_id": 10000010, "catalog": 20, "x": 5000, "y": 6000},
                    ],
                }
                return by_world[wid], None

        provider = OfficialPearPalProvider(
            enabled=True,
            client=MultiWorldClient(),
            background=False,
        )
        miraland_points = provider.list_points(map_name="miraland")
        cicia_names = [
            p.name for p in miraland_points if p.detail.get("world_id") == "12000043"
        ]
        self.assertEqual(len(cicia_names), 2)
        self.assertTrue(all(name.startswith("西西亚副本 · ") for name in cicia_names))
        self.assertEqual(len(provider.list_points(map_name="firework")), 1)
        self.assertEqual(len(provider.list_points(map_name="serenity")), 1)
        self.assertEqual(len(provider.list_points(map_name="danqing")), 1)
        self.assertEqual(
            provider.get_data_status()["map_names"],
            ["miraland", "wanxiang", "firework", "serenity", "danqing"],
        )

    def test_island_zoom_scales_are_finite_positive(self) -> None:
        for map_name in ("firework", "serenity", "danqing"):
            for level in ("first", "second", "third"):
                scale = _zoom_scale_for_level(map_name, level)
                self.assertGreater(scale, 0.0)

    def test_island_map_assets_loaded_with_expected_dimensions(self) -> None:
        from whimbox.map.detection.map_assets import MAP_ASSETS_DICT

        expected_shapes = {
            "firework": ((1536, 2048), (384, 512)),
            "serenity": ((1536, 2048), (384, 512)),
            "danqing": ((2560, 3072), (640, 768)),
        }
        for map_name, (shape_05x, shape_0125x) in expected_shapes.items():
            assets = MAP_ASSETS_DICT[map_name]
            self.assertEqual(assets["luma_05x"].img.shape[:2], shape_05x)
            self.assertEqual(assets["luma_0125x"].img.shape[:2], shape_0125x)
            self.assertEqual(assets["mask_0125x"].img.shape[:2], shape_0125x)


class PearPalCacheTtlTests(unittest.TestCase):
    def test_fresh_cache_hits_and_expired_cache_refreshes(self) -> None:
        from whimbox.map.mask.pearpal_debug import (
            CACHE_SCHEMA_VERSION,
            PearPalPublicDebugClient,
        )

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            (cache_dir / "cache-meta.json").write_text(
                json.dumps({"schema_version": CACHE_SCHEMA_VERSION}),
                encoding="utf-8",
            )
            cache_file = cache_dir / "catalog-cn-world-1-zh-cn.json"
            cache_file.write_text(json.dumps({"code": 0, "data": {"list": ["old"]}}), encoding="utf-8")

            client = PearPalPublicDebugClient(
                client_id="1106",
                cache_dir=cache_dir,
                cache_ttl_seconds=60.0,
            )
            with patch.object(client, "_request") as req:
                payload, result = client.fetch_catalog("1")
                self.assertTrue(result.cache_hit)
                self.assertEqual(payload, {"code": 0, "data": {"list": ["old"]}})
                req.assert_not_called()

            old_mtime = time.time() - 120.0
            os.utime(cache_file, (old_mtime, old_mtime))

            with patch.object(
                client,
                "_request",
                return_value=(json.dumps({"code": 0, "data": {"list": ["new"]}}).encode("utf-8"), {}),
            ) as req:
                payload, result = client.fetch_catalog("1")
                self.assertFalse(result.cache_hit)
                self.assertEqual(payload, {"code": 0, "data": {"list": ["new"]}})
                req.assert_called_once()

    def test_expired_cache_falls_back_on_network_error(self) -> None:
        from whimbox.map.mask.pearpal_debug import (
            CACHE_SCHEMA_VERSION,
            PearPalPublicDebugClient,
        )

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            (cache_dir / "cache-meta.json").write_text(
                json.dumps({"schema_version": CACHE_SCHEMA_VERSION}),
                encoding="utf-8",
            )
            cache_file = cache_dir / "catalog-cn-world-1-zh-cn.json"
            cache_file.write_text(json.dumps({"code": 0, "data": {"list": ["stale"]}}), encoding="utf-8")
            old_mtime = time.time() - 120.0
            os.utime(cache_file, (old_mtime, old_mtime))

            client = PearPalPublicDebugClient(
                client_id="1106",
                cache_dir=cache_dir,
                cache_ttl_seconds=60.0,
            )
            with patch.object(client, "_request", side_effect=RuntimeError("offline")):
                payload, result = client.fetch_catalog("1")
                self.assertTrue(result.cache_hit)
                self.assertEqual(payload, {"code": 0, "data": {"list": ["stale"]}})

    def test_missing_schema_meta_clears_legacy_cache_files(self) -> None:
        from whimbox.map.mask.pearpal_debug import (
            CACHE_SCHEMA_VERSION,
            PearPalPublicDebugClient,
        )

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            legacy_file = cache_dir / "catalog-cn-world-1-zh-cn.json"
            legacy_file.write_text(json.dumps({"code": 0, "data": {"list": ["legacy"]}}), encoding="utf-8")

            client = PearPalPublicDebugClient(
                client_id="1106",
                cache_dir=cache_dir,
                cache_ttl_seconds=86400.0,
            )
            with patch.object(
                client,
                "_request",
                return_value=(json.dumps({"code": 0, "data": {"list": ["fresh"]}}).encode("utf-8"), {}),
            ) as req:
                payload, result = client.fetch_catalog("1")
                self.assertFalse(result.cache_hit)
                self.assertEqual(payload, {"code": 0, "data": {"list": ["fresh"]}})
                req.assert_called_once()
            meta = json.loads((cache_dir / "cache-meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["schema_version"], CACHE_SCHEMA_VERSION)


def _synthetic_bigmap_frame(
    map_name: str,
    center_1x: tuple[float, float],
    map_scale: float,
    screen_w: int,
    screen_h: int,
) -> np.ndarray:
    import cv2
    from whimbox.map.detection.map_assets import MAP_ASSETS_DICT

    map_05x = MAP_ASSETS_DICT[map_name]["luma_05x"].img
    scale_05x = map_scale * 0.5
    cx_05x = center_1x[0] * 0.5
    cy_05x = center_1x[1] * 0.5
    yy, xx = np.indices((screen_h, screen_w), dtype=np.float32)
    map_x = (xx - screen_w / 2.0) * scale_05x + cx_05x
    map_y = (yy - screen_h / 2.0) * scale_05x + cy_05x
    gray = cv2.remap(map_05x, map_x, map_y, cv2.INTER_LINEAR)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGRA)


class SiftBigMapMatcherTests(unittest.TestCase):
    def test_sift_cold_acquire_and_cache_reload_16_9(self) -> None:
        import math
        from whimbox.map.mask.sift_bigmap_matcher import SiftBigMapMatcher

        center_1x = (2048.0, 1536.0)
        map_scale = 1.15
        frame = _synthetic_bigmap_frame("firework", center_1x, map_scale, 1920, 1080)

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            matcher1 = SiftBigMapMatcher("firework", cache_dir=cache_dir)
            pos1, scale1, diag1 = matcher1.locate(frame)
            self.assertIsNotNone(pos1, diag1)
            self.assertIsNotNone(scale1, diag1)
            assert pos1 is not None and scale1 is not None
            self.assertLessEqual(math.hypot(pos1[0] - center_1x[0], pos1[1] - center_1x[1]), 8.0)
            self.assertLessEqual(abs(scale1 - map_scale) / map_scale, 0.03)

            cache_files = list(cache_dir.glob("sift_firework_*.npz"))
            self.assertEqual(len(cache_files), 1)

            matcher2 = SiftBigMapMatcher("firework", cache_dir=cache_dir)
            pos2, scale2, diag2 = matcher2.locate(frame)
            self.assertIsNotNone(pos2, diag2)
            self.assertIsNotNone(scale2, diag2)
            assert pos2 is not None and scale2 is not None
            self.assertLessEqual(math.hypot(pos2[0] - center_1x[0], pos2[1] - center_1x[1]), 8.0)
            self.assertLessEqual(abs(scale2 - map_scale) / map_scale, 0.03)

    def test_terrain_pose_local_tracking_and_scale_residual_16_10(self) -> None:
        import math
        from whimbox.map.mask.sift_bigmap_matcher import SiftBigMapMatcher

        center1 = (3072.0, 2560.0)
        scale1 = 0.90
        frame1 = _synthetic_bigmap_frame("danqing", center1, scale1, 1920, 1200)

        with tempfile.TemporaryDirectory() as directory:
            matcher = SiftBigMapMatcher("danqing", cache_dir=Path(directory))
            pos1, matched_scale1, diag1 = matcher.locate(frame1)
            self.assertIsNotNone(pos1, diag1)
            self.assertIsNotNone(matched_scale1, diag1)
            assert pos1 is not None and matched_scale1 is not None
            self.assertLessEqual(math.hypot(pos1[0] - center1[0], pos1[1] - center1[1]), 8.0)

            center2 = (3120.0, 2520.0)
            scale2 = 0.95
            frame2 = _synthetic_bigmap_frame("danqing", center2, scale2, 1920, 1200)
            pos2, matched_scale2, diag2 = matcher.locate(frame2, hint_1x=pos1)
            self.assertIsNotNone(pos2, diag2)
            self.assertIsNotNone(matched_scale2, diag2)
            assert pos2 is not None and matched_scale2 is not None
            self.assertLessEqual(math.hypot(pos2[0] - center2[0], pos2[1] - center2[1]), 8.0)
            self.assertLessEqual(abs(matched_scale2 - scale2) / scale2, 0.03)

    def test_hybrid_provider_tracks_continuous_zoom_without_zoom_icons(self) -> None:
        from whimbox.map.mask.coordinate import point_to_visible
        from whimbox.map.mask.models import MapMaskPoint
        from whimbox.map.mask.sift_bigmap_matcher import SiftBigMapMatcher

        center_1x = (2048.0, 1536.0)
        map_scale = 1.05
        frame = _synthetic_bigmap_frame("firework", center_1x, map_scale, 1920, 1200)

        manual_provider = Mock()
        manual_provider.get_viewport.return_value = ViewportResult(
            viewport=None,
            mode="manual-calibration",
            source="manual-calibration",
            calibration_error="no calibration",
        )
        provider = HybridAutoCenterViewportProvider(manual_provider)

        with tempfile.TemporaryDirectory() as directory:
            provider._sift_matchers["firework"] = SiftBigMapMatcher(
                "firework",
                cache_dir=Path(directory),
            )
            result = provider.get_viewport(map_name="firework", captured_image=frame)

        self.assertIsNotNone(result.viewport)
        assert result.viewport is not None
        self.assertEqual(result.matching_status, "matching_accepted")
        self.assertEqual(result.zoom_status, "supported")
        self.assertEqual(result.zoom_level, "continuous")
        self.assertEqual(result.map_scale_source, "sift-continuous")

        pt = MapMaskPoint(
            id="center-pt",
            label_id="chest",
            name="宝箱",
            map_name="firework",
            image_x=center_1x[0],
            image_y=center_1x[1],
        )
        projected = point_to_visible(pt, result.viewport)
        self.assertIsNotNone(projected)
        assert projected is not None
        self.assertLessEqual(abs(projected.screen_x - 960.0), 5.0)
        self.assertLessEqual(abs(projected.screen_y - 600.0), 5.0)


if __name__ == "__main__":
    unittest.main()
