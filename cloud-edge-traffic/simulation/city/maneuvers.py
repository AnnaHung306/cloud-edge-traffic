"""Keep the native insertion area clear of continuous lane-change rear sweep."""

ENTRY_STRAIGHT_METRES = 30.0
EXIT_STRAIGHT_METRES = 50.0


def lane_change_locked(car, metadata):
    return bool(metadata.get("regions")) and (
        car["edge"].startswith(":")
        or car.get("junction_lane_locked", False)
        or car["position_on_lane"] < ENTRY_STRAIGHT_METRES
        or not car.get("lane_change_admitted", True)
        or (
            metadata.get("safety_profile", "merge_safe") == "merge_safe"
            and car.get("distance_to_lane_end", float("inf")) <= EXIT_STRAIGHT_METRES
        )
    )
