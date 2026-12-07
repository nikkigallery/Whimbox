"""Keep standalone PearPal data clients independent of the game overlay."""

def __getattr__(name):
    if name == "map_mask_service":
        from .service import map_mask_service
        return map_mask_service
    raise AttributeError(name)

__all__ = ["map_mask_service"]
