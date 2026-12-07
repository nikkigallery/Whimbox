import unittest
from unittest.mock import Mock, patch

from whimbox.task.daily_task.starsea_task import change_music_task as music


class GramophoneTest(unittest.TestCase):
    def setUp(self):
        self.task = object.__new__(music.ChangeMusicTask)
        self.task.need_stop = Mock(return_value=False)
        self.itt = self.enterContext(patch.object(music, "itt"))
        self.itt.ocr_and_detect_posi.return_value = {"正在播放": [80, 0, 136, 20]}
        self.read = self.enterContext(patch.object(music, "_read"))
        self.click = self.enterContext(patch.object(music.AnchorPosi, "click", autospec=True))
        self.state = {music._TRACK: "原曲", music._PLAY: music._CANCEL, music._SWITCH: "切换歌单"}
        self.read.side_effect = lambda area, **kwargs: self.state.get(area, "")
        self.click.side_effect = self.on_click

    def on_click(self, pos):
        if pos is music._ROWS[0].position:
            self.state[music._TRACK] = self.state[music._ROWS[0]]
            self.state[music._PLAY] = music._SET
        elif pos is music._SWITCH.position:
            self.state.update({music._TITLE: "唱片详情", music._ALBUM_PLAY: music._CANCEL})
        else:
            for area in (music._PLAY, music._ALBUM_PLAY):
                if pos is area.position:
                    self.state[area] = music._SET if self.state[area] == music._CANCEL else music._CANCEL

    def test_prefers_unlocked_track_and_confirms_playback(self):
        self.state[music._ROWS[0]] = "另一首歌"
        self.assertTrue(self.task._change_music())
        self.assertEqual([c.args[0] for c in self.click.call_args_list],
                         [music._ROWS[0].position, music._PLAY.position])
        self.assertEqual(self.state[music._PLAY], music._CANCEL)

    def test_selects_other_album(self):
        self.itt.move_and_click.side_effect = lambda *a, **k: self.state.update({music._ALBUM_PLAY: music._SET})
        self.assertTrue(self.task._change_music())
        self.itt.move_and_click.assert_called_once_with((music._ALBUM_X[1], 711), anchor=music.ANCHOR_CENTER)
        self.assertEqual(self.state[music._ALBUM_PLAY], music._CANCEL)

    def test_only_one_album_cancels_then_reenables(self):
        self.assertTrue(self.task._change_music())
        self.assertEqual([c.args[0] for c in self.click.call_args_list],
                         [music._SWITCH.position, music._ALBUM_PLAY.position, music._ALBUM_PLAY.position])
        self.assertEqual(self.state[music._ALBUM_PLAY], music._CANCEL)

    def test_no_success_when_play_button_does_not_change(self):
        self.state[music._PLAY] = music._SET
        self.click.side_effect = None
        self.assertFalse(self.task._change_music())

    def test_old_prompt_does_not_enter_playlist_but_new_prompt_must(self):
        for prompt in ("更改音乐", "编辑歌单"):
            self.task._prompt = Mock(return_value=prompt)
            self.task.update_task_result = Mock()
            with patch.object(music.ui_control, "wait_for_page", return_value=False) as wait:
                self.task.step1()
            if prompt == "更改音乐":
                wait.assert_not_called()
                self.task.update_task_result.assert_not_called()
            else:
                wait.assert_called_once_with(music.page_gramophone)
                self.assertEqual(self.task.update_task_result.call_args.kwargs["status"], music.STATE_TYPE_FAILED)
