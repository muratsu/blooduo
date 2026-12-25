"""Case definitions for the visual/interaction audits."""

from cases import chat_submit, drag_player, gold_drag, health_update, resize_stack, target_occlusion

CASES = [
    drag_player.CASE,
    health_update.CASE,
    target_occlusion.CASE,
    gold_drag.CASE,
    chat_submit.CASE,
    resize_stack.CASE,
]

CASES_BY_ID = {case.id: case for case in CASES}
