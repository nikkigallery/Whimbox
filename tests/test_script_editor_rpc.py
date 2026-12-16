import json
import os
import tempfile
import unittest
from unittest.mock import patch

from pydantic import ValidationError

from whimbox.common.game_keybinds import GAME_KEYBIND_ATTRIBUTES
import whimbox.common.scripts_manager as sm_module
from whimbox.common.scripts_manager import ScriptsManager
from whimbox.rpc_method_groups import handle_script_method


class ScriptEditorRpcTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.scripts_dir = self._tmpdir.name
        self._script_path_patch = patch.object(sm_module, "SCRIPT_PATH", self.scripts_dir)
        self._script_path_patch.start()

        self.manager = object.__new__(ScriptsManager)
        self.manager._initialized = False
        self.manager.__init__()

        self._mgr_patch = patch("whimbox.rpc_method_groups.scripts_manager", self.manager)
        self._mgr_patch.start()

    def tearDown(self):
        self._mgr_patch.stop()
        self._script_path_patch.stop()
        self._tmpdir.cleanup()

    def test_editor_meta_returns_all_game_keys(self):
        meta = handle_script_method("script.editor_meta", {})
        keys = meta["game_keys"]
        self.assertEqual([item["value"] for item in keys], list(GAME_KEYBIND_ATTRIBUTES.keys()))
        self.assertTrue(all(item["label"] for item in keys))

    @patch("whimbox.rpc_method_groups.emit_event")
    def test_save_and_get_path_with_loops_and_game_key(self, emit_event):
        route_data = {
            "info": {
                "name": "测试采集路线",
                "type": "采集",
                "target": "星愿草",
                "count": 3,
                "region": "花愿镇",
                "map": "miraland",
                "update_time": "2026-12-14 10:00:00",
                "version": "2.2",
                "test_mode": False,
            },
            "points": [
                {
                    "id": 1,
                    "move_mode": "WALK",
                    "point_type": "TARGET",
                    "action": "TELEPORT",
                    "position": [100.0, 200.0],
                },
                {
                    "id": 2,
                    "move_mode": "WALK",
                    "point_type": "TARGET",
                    "action": "GAME_KEY_CLICK",
                    "action_params": "interaction",
                    "position": [110.0, 205.0],
                },
            ],
            "loops": [
                {"id": "loop_1", "start_point_id": 1, "end_point_id": 2, "loop_count": 2},
            ],
        }

        saved = handle_script_method(
            "script.save",
            {"category": "path", "data": route_data},
        )
        self.assertTrue(saved["ok"])
        self.assertEqual(saved["name"], "测试采集路线")
        self.assertEqual(saved["path_count"], 1)
        emit_event.assert_called_once()
        event_name, event_payload = emit_event.call_args[0]
        self.assertEqual(event_name, "event.scripts.changed")
        self.assertEqual(event_payload["source"], "editor")

        loaded = handle_script_method(
            "script.get",
            {"category": "path", "name": "测试采集路线"},
        )
        self.assertFalse(loaded["is_default"])
        self.assertFalse(loaded["is_subscribed_file"])
        self.assertEqual(loaded["data"]["info"]["version"], "2.2")
        self.assertEqual(len(loaded["data"]["points"]), 2)
        self.assertEqual(len(loaded["data"]["loops"]), 1)

    @patch("whimbox.rpc_method_groups.emit_event")
    def test_save_and_get_macro_and_music(self, emit_event):
        macro_data = {
            "info": {
                "name": "测试嵌套宏",
                "type": "宏",
                "update_time": "2026-12-14 10:05:00",
                "version": "3.2",
                "aspect_ratio": "16:9",
            },
            "steps": [
                {"type": "loop", "loop_count": 2, "loop_steps": 2},
                {"type": "game_key", "key": "interaction", "action": "press"},
                {"type": "gap", "duration": 0.2},
            ],
        }
        saved_macro = handle_script_method(
            "script.save",
            {"category": "macro", "data": macro_data},
        )
        self.assertTrue(saved_macro["ok"])
        self.assertEqual(saved_macro["macro_count"], 1)

        loaded_macro = handle_script_method(
            "script.get",
            {"category": "macro", "name": "测试嵌套宏"},
        )
        self.assertEqual(loaded_macro["data"]["info"]["type"], "宏")
        self.assertEqual(len(loaded_macro["data"]["steps"]), 3)

        music_data = {
            "info": {
                "name": "小星星",
                "type": "乐谱",
                "update_time": "2026-12-14 10:06:00",
                "version": "3.0",
            },
            "steps": [
                {"type": "keyboard", "key": "a", "action": "press"},
                {"type": "gap", "duration": 0.25},
                {"type": "keyboard", "key": "a", "action": "release"},
            ],
        }
        saved_music = handle_script_method(
            "script.save",
            {"category": "music", "data": music_data},
        )
        self.assertTrue(saved_music["ok"])
        self.assertEqual(saved_music["music_count"], 1)

        loaded_music = handle_script_method(
            "script.get",
            {"category": "music", "name": "小星星"},
        )
        self.assertEqual(loaded_music["data"]["info"]["type"], "乐谱")
        with self.assertRaises(ValueError):
            handle_script_method("script.get", {"category": "macro", "name": "小星星"})

    @patch("whimbox.rpc_method_groups.emit_event")
    def test_rename_local_script_removes_old_file(self, _emit_event):
        macro_v1 = {
            "info": {
                "name": "旧名称宏",
                "type": "宏",
                "update_time": "2026-12-14 10:00:00",
                "version": "3.0",
            },
            "steps": [{"type": "gap", "duration": 0.5}],
        }
        first = handle_script_method("script.save", {"category": "macro", "data": macro_v1})
        old_path = first["file_path"]
        self.assertTrue(os.path.exists(old_path))

        macro_v2 = {
            **macro_v1,
            "info": {**macro_v1["info"], "name": "新名称宏", "update_time": "2026-12-14 10:01:00"},
        }
        second = handle_script_method(
            "script.save",
            {"category": "macro", "data": macro_v2, "original_name": "旧名称宏"},
        )
        self.assertTrue(os.path.exists(second["file_path"]))
        self.assertFalse(os.path.exists(old_path))

    @patch("whimbox.rpc_method_groups.emit_event")
    def test_subscribed_md5_script_cannot_be_overwritten_silently_and_is_preserved_on_save_as(self, _emit_event):
        md5_path = os.path.join(self.scripts_dir, "a" * 32 + ".json")
        subscribed_data = {
            "info": {
                "name": "订阅路线",
                "type": "采集",
                "map": "miraland",
                "update_time": "2026-12-14 09:00:00",
                "version": "2.0",
            },
            "points": [
                {
                    "id": 1,
                    "move_mode": "WALK",
                    "point_type": "TARGET",
                    "action": "TELEPORT",
                    "position": [0.0, 0.0],
                }
            ],
        }
        with open(md5_path, "w", encoding="utf-8") as f:
            json.dump(subscribed_data, f, ensure_ascii=False)
        self.manager.init_scripts_dict()

        loaded = handle_script_method("script.get", {"category": "path", "name": "订阅路线"})
        self.assertTrue(loaded["is_subscribed_file"])
        listed = handle_script_method("script.query_path", {})
        self.assertEqual(listed[0]["source"], "cloud")

        # Saving with the same name without overwrite should be rejected
        with self.assertRaises(ValueError):
            handle_script_method(
                "script.save",
                {
                    "category": "path",
                    "data": subscribed_data,
                    "original_name": "订阅路线",
                    "overwrite": False,
                },
            )

        # Explicit overwrite updates the subscribed <md5>.json file in place without creating duplicates
        overwritten = handle_script_method(
            "script.save",
            {
                "category": "path",
                "data": {
                    **subscribed_data,
                    "info": {**subscribed_data["info"], "target": "已修改目标"},
                },
                "original_name": "订阅路线",
                "overwrite": True,
            },
        )
        self.assertEqual(os.path.abspath(overwritten["file_path"]), os.path.abspath(md5_path))
        self.assertEqual(overwritten["path_count"], 1)

        # Save As with a new name preserves the subscribed <md5>.json file
        copy_data = {
            **subscribed_data,
            "info": {**subscribed_data["info"], "name": "订阅路线_副本"},
        }
        saved = handle_script_method(
            "script.save",
            {
                "category": "path",
                "data": copy_data,
                "original_name": "订阅路线",
            },
        )
        self.assertTrue(os.path.exists(md5_path))
        self.assertTrue(os.path.exists(saved["file_path"]))
        self.assertEqual(saved["path_count"], 2)

    def test_save_rejects_invalid_payloads_and_duplicate_names(self):
        with self.assertRaises(ValidationError):
            handle_script_method(
                "script.save",
                {
                    "category": "macro",
                    "data": {
                        "info": {"name": "坏版本宏", "type": "宏", "version": "3.0"},
                        "steps": [{"type": "game_key", "key": "interaction", "action": "press"}],
                    },
                },
            )

        with self.assertRaises(ValueError):
            handle_script_method(
                "script.save",
                {
                    "category": "path",
                    "data": {
                        "info": {"name": "空路线", "version": "2.0"},
                        "points": [],
                    },
                },
            )

        valid_macro = {
            "info": {"name": "重名宏", "type": "宏", "version": "3.0"},
            "steps": [{"type": "gap", "duration": 0.1}],
        }
        with patch("whimbox.rpc_method_groups.emit_event"):
            handle_script_method("script.save", {"category": "macro", "data": valid_macro})
            with self.assertRaises(ValueError):
                handle_script_method("script.save", {"category": "macro", "data": valid_macro})
            # Explicit overwrite succeeds
            overwritten = handle_script_method(
                "script.save",
                {"category": "macro", "data": valid_macro, "overwrite": True},
            )
            self.assertTrue(overwritten["ok"])


if __name__ == "__main__":
    unittest.main()
