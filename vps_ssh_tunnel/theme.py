from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Theme:
    name: str
    window_bg: str
    surface: str
    card_border: str
    card_shadow: str
    text: str
    text_secondary: str
    muted: str
    subtle: str
    accent: str
    accent_text: str
    entry_bg: str
    field_border: str
    focus_border: str
    disabled_fg: str
    select_bg: str
    select_fg: str
    icon_neutral: str
    log_bg: str
    log_border: str
    log_text: str
    button_bg: str
    button_hover: str
    button_pressed: str
    button_outline: str
    button_outline_hover: str
    button_text: str
    button_icon: str
    button_hint: str
    button_disabled_bg: str
    button_disabled_outline: str
    button_disabled_text: str
    button_disabled_icon: str
    button_disabled_hint: str
    primary_bg: str
    primary_hover: str
    primary_pressed: str
    primary_outline: str
    primary_outline_hover: str
    primary_text: str
    primary_icon: str
    primary_hint: str
    service_active_bg: str
    service_active_hover: str
    service_active_outline: str
    service_active_text: str
    service_active_hint: str
    service_active_hint_disabled: str
    dot_halo: str
    dot_active: str
    dot_inactive: str
    toggle_on: str
    toggle_off: str
    toggle_on_disabled: str
    toggle_off_disabled: str
    toggle_knob: str
    toggle_knob_outline: str
    pill_ok_bg: str
    pill_ok_dot: str
    pill_ok_text: str
    pill_bad_bg: str
    pill_bad_dot: str
    pill_bad_text: str
    pill_unknown_bg: str
    pill_unknown_dot: str
    pill_unknown_text: str
    scroll_trough: str
    scroll_thumb: str
    scroll_thumb_hover: str
    scroll_arrow: str
    dialog_body: str
    auto_disabled: str


LIGHT_THEME = Theme(
    name="light",
    window_bg="#F2F6FD",
    surface="#FFFFFF",
    card_border="#E1E8F3",
    card_shadow="#E4EBF6",
    text="#172033",
    text_secondary="#3E4C63",
    muted="#69768A",
    subtle="#8A96A8",
    accent="#315AF2",
    accent_text="#2446C6",
    entry_bg="#FBFCFE",
    field_border="#D8E1EE",
    focus_border="#5B7CFF",
    disabled_fg="#8792A6",
    select_bg="#D4E2FF",
    select_fg="#172033",
    icon_neutral="#61728A",
    log_bg="#F8FAFD",
    log_border="#E1E8F2",
    log_text="#26334B",
    button_bg="#F4F6FB",
    button_hover="#EAF0F8",
    button_pressed="#DFE8F4",
    button_outline="#D9E3F0",
    button_outline_hover="#CBD8EA",
    button_text="#172033",
    button_icon="#61728A",
    button_hint="#7E8B9E",
    button_disabled_bg="#F7F9FC",
    button_disabled_outline="#EBF0F6",
    button_disabled_text="#9BA7B8",
    button_disabled_icon="#91A0B3",
    button_disabled_hint="#A8B3C3",
    primary_bg="#E9EFFF",
    primary_hover="#DDE7FF",
    primary_pressed="#D2DEFF",
    primary_outline="#B6C7FF",
    primary_outline_hover="#8FA7FF",
    primary_text="#2446C6",
    primary_icon="#61728A",
    primary_hint="#5872AD",
    service_active_bg="#EAF8EF",
    service_active_hover="#E3F6EA",
    service_active_outline="#A2DBB8",
    service_active_text="#1E4E38",
    service_active_hint="#1F955B",
    service_active_hint_disabled="#5C9E7B",
    dot_halo="#D9F2E2",
    dot_active="#1DAF61",
    dot_inactive="#A9B5C5",
    toggle_on="#315AF2",
    toggle_off="#CAD5E4",
    toggle_knob="#FFFFFF",
    toggle_knob_outline="#D6DEEA",
    toggle_on_disabled="#B9C9F4",
    toggle_off_disabled="#DCE3ED",
    pill_ok_bg="#E3F6EB",
    pill_ok_dot="#1BA65C",
    pill_ok_text="#157345",
    pill_bad_bg="#FDECEE",
    pill_bad_dot="#E04C59",
    pill_bad_text="#A22C3A",
    pill_unknown_bg="#EBF0F6",
    pill_unknown_dot="#8392A6",
    pill_unknown_text="#526176",
    scroll_trough="#F8FAFD",
    scroll_thumb="#D7E0ED",
    scroll_thumb_hover="#BFCBE0",
    scroll_arrow="#64748B",
    dialog_body="#3E4C63",
    auto_disabled="#8D98AA",
)


DARK_THEME = Theme(
    name="dark",
    window_bg="#0B111B",
    surface="#141B28",
    card_border="#26334A",
    card_shadow="#060A12",
    text="#EDF3FC",
    text_secondary="#C3D0E2",
    muted="#98A9C0",
    subtle="#71839C",
    accent="#7FA5FF",
    accent_text="#B9CFFF",
    entry_bg="#0F1622",
    field_border="#2A3850",
    focus_border="#7FA5FF",
    disabled_fg="#64758F",
    select_bg="#29467D",
    select_fg="#FFFFFF",
    icon_neutral="#9FB1C9",
    log_bg="#0F1622",
    log_border="#28364D",
    log_text="#D5DFEF",
    button_bg="#1B2638",
    button_hover="#24334B",
    button_pressed="#2A3B56",
    button_outline="#2C3B53",
    button_outline_hover="#425674",
    button_text="#E9F0FA",
    button_icon="#9FB1C9",
    button_hint="#879AB4",
    button_disabled_bg="#131B28",
    button_disabled_outline="#1D2A3D",
    button_disabled_text="#63748C",
    button_disabled_icon="#506078",
    button_disabled_hint="#506078",
    primary_bg="#1D3260",
    primary_hover="#263F77",
    primary_pressed="#2C4988",
    primary_outline="#37599B",
    primary_outline_hover="#5278C6",
    primary_text="#DBE7FF",
    primary_icon="#9FB1C9",
    primary_hint="#93AEDD",
    service_active_bg="#173528",
    service_active_hover="#1D4131",
    service_active_outline="#37785A",
    service_active_text="#D6F6E4",
    service_active_hint="#7AD8A2",
    service_active_hint_disabled="#62A887",
    dot_halo="#1E4B36",
    dot_active="#43D18A",
    dot_inactive="#64758C",
    toggle_on="#5A82FF",
    toggle_off="#34425A",
    toggle_knob="#F5F8FD",
    toggle_knob_outline="#26344B",
    toggle_on_disabled="#334A7D",
    toggle_off_disabled="#253247",
    pill_ok_bg="#163629",
    pill_ok_dot="#40D388",
    pill_ok_text="#B1EFCC",
    pill_bad_bg="#3B1E26",
    pill_bad_dot="#FF8792",
    pill_bad_text="#FFC4CA",
    pill_unknown_bg="#263247",
    pill_unknown_dot="#91A3BC",
    pill_unknown_text="#C1CEE0",
    scroll_trough="#0F1622",
    scroll_thumb="#2A3950",
    scroll_thumb_hover="#405470",
    scroll_arrow="#8FA3BF",
    dialog_body="#C4D0E2",
    auto_disabled="#697C96",
)


def theme_for_dark(is_dark: bool) -> Theme:
    return DARK_THEME if is_dark else LIGHT_THEME
