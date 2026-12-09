import cv2
from whimbox.common.utils.asset_utils import *
from whimbox.common.cvars import *

class PosiTemplate(AssetBase):
    def __init__(self, name = None, posi=None, img_path=None, anchor=ANCHOR_TOP_LEFT, expand=False):
        """坐标管理类

        Args:
            posi (AnchorPosi, optional): 可选。若有，则使用该坐标. Defaults to None.
            img_path (str, optional): 可选。若有，则使用该图片。图片应符合bbg格式. Defaults to None.
            anchor (str, optional): 可选。锚点类型. Defaults to ANCHOR_TOP_LEFT.
            expand (bool, optional): 可选。是否在垂直方向上扩展. Defaults to False.
        """
        if name is None:
            super().__init__(get_name_from_caller(depth=2))
        else:
            super().__init__(name)
        self.anchor = anchor
        self._position = None
        self.expand = expand
        self._img_path = img_path
        
        if posi is None and self._img_path is None:
            self._img_path = self.get_img_path()

        if posi != None:
            self._position = posi

    def _ensure_loaded(self):
        if self._position is not None:
            return
        image = cv2.imread(self._img_path)
        if image is None:
            raise FileNotFoundError(f"image not found or unreadable: {self._img_path}")
        self._position = asset_get_bbox(image, anchor=self.anchor, expand=self.expand)

    @property
    def position(self):
        self._ensure_loaded()
        return self._position

    @position.setter
    def position(self, value):
        self._position = value


class Area(PosiTemplate):
    def __init__(self, name=None, anchor=ANCHOR_TOP_LEFT, expand=False, *, bounds: tuple[int, int, int, int] | None = None):
        """bounds 为 1920×1080 基准的 (左, 上, 右, 下)，右、下不含；不传则沿用同名图片。"""
        if name is None:
            name = get_name_from_caller(depth=2)
        position = None
        if bounds is not None:
            x1, y1, x2, y2 = bounds
            if x2 <= x1 or y2 <= y1:
                raise ValueError(f"{name}: 区域宽高必须大于 0，当前 bounds={bounds}")
            position = AnchorPosi(x1, y1, x2, y2, anchor=anchor, expand=expand)
        super().__init__(name, posi=position, anchor=anchor, expand=expand)
    
    def center_position(self):
        return self.position.get_center()
    
    def click(self, target_box=None, offset=(0, 0)):
        self.position.click(target_box=target_box, offset=offset)
