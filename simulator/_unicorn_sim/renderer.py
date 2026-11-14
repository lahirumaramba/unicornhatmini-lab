"""Pygame desktop window renderer and input handler for Unicorn HAT Mini."""

from __future__ import annotations

import os
import queue
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame

from _unicorn_sim.state import (
    PHYSICAL_COLS,
    PHYSICAL_ROWS,
    PIN_A,
    PIN_B,
    PIN_X,
    PIN_Y,
    RGB,
    SimulatorState,
    WindowClosedInterrupt,
    get_state,
)


_ORIG_EXCEPTHOOK = sys.excepthook


def _quiet_window_close_excepthook(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, WindowClosedInterrupt):
        return
    _ORIG_EXCEPTHOOK(exc_type, exc_value, exc_tb)


sys.excepthook = _quiet_window_close_excepthook

# Window & PCB geometry
WINDOW_WIDTH = 920
WINDOW_HEIGHT = 430
PCB_MARGIN_X = 24
PCB_MARGIN_Y = 24
PCB_WIDTH = WINDOW_WIDTH - 2 * PCB_MARGIN_X
PCB_HEIGHT = WINDOW_HEIGHT - 2 * PCB_MARGIN_Y

# 17x7 LED matrix geometry
CELL_PITCH = 36
LED_SIZE = 24
LED_RADIUS = 5
GLOW_RADIUS = 26

GRID_WIDTH = (PHYSICAL_COLS - 1) * CELL_PITCH + LED_SIZE
GRID_HEIGHT = (PHYSICAL_ROWS - 1) * CELL_PITCH + LED_SIZE
GRID_ORIGIN_X = (WINDOW_WIDTH - GRID_WIDTH) // 2
GRID_ORIGIN_Y = (WINDOW_HEIGHT - GRID_HEIGHT) // 2 + 4

# Colors
BG_COLOR = (16, 18, 24)
PCB_COLOR = (24, 27, 34)
PCB_BORDER_COLOR = (52, 58, 72)
MOUNT_RING_COLOR = (196, 164, 92)
MOUNT_HOLE_COLOR = BG_COLOR
LED_OFF_COLOR = (38, 42, 52)
LED_BEZEL_COLOR = (54, 59, 72)
TEXT_PRIMARY = (224, 230, 242)
TEXT_MUTED = (132, 142, 164)
ACCENT_PRESSED = (90, 200, 250)


@dataclass(frozen=True)
class ButtonSpec:
    pin: int
    label: str
    hint: str
    rect: pygame.Rect
    label_side: str  # "right" or "left"


def _load_font(
    names: str,
    size: int,
    fallback_size: int,
    bold: bool = False,
    font_paths: tuple[str, ...] = (),
) -> pygame.font.Font:
    for path in font_paths:
        if os.path.isfile(path):
            try:
                font = pygame.font.Font(path, size)
                font.set_bold(bold)
                return font
            except OSError:
                continue
    try:
        return pygame.font.SysFont(names, size, bold=bold)
    except OSError:
        font = pygame.font.Font(None, fallback_size)
        font.set_bold(bold)
        return font


def _apply_perceptual_brightness(rgb: RGB, brightness: float) -> RGB:
    """Scale RGB so low hardware brightness values (e.g. 0.1-0.2) stay vivid on LCDs."""
    r, g, b = rgb
    if brightness <= 0.0 or (r == 0 and g == 0 and b == 0):
        return (0, 0, 0)
    scale = 0.50 + 0.50 * (brightness**0.5)
    return (
        min(255, int(round(r * scale))),
        min(255, int(round(g * scale))),
        min(255, int(round(b * scale))),
    )


def _create_glow_kernel(radius: int) -> pygame.Surface:
    """Pre-compute a smooth quadratic falloff grayscale surface for additive LED bloom."""
    size = radius * 2
    surf = pygame.Surface((size, size))
    center = radius - 0.5
    for x in range(size):
        for y in range(size):
            dist = ((x - center) ** 2 + (y - center) ** 2) ** 0.5 / radius
            if dist < 1.0:
                intensity = int(72 * ((1.0 - dist) ** 2.2))
                surf.set_at((x, y), (intensity, intensity, intensity))
    return surf


class SimulatorRenderer:
    """Manages the Pygame window, PCB/LED drawing, and mouse/keyboard button input."""

    def __init__(
        self,
        state: SimulatorState | None = None,
        async_callbacks: bool = False,
    ) -> None:
        self._state = state or get_state()
        self._async_callbacks = async_callbacks
        self._initialized = False
        self._pumping = False
        self._screen: pygame.Surface | None = None
        self._glow_surface: pygame.Surface | None = None
        self._font_title: pygame.font.Font | None = None
        self._font_btn: pygame.font.Font | None = None
        self._font_hint: pygame.font.Font | None = None

        self._held_keys_by_pin: dict[int, set[int]] = {
            PIN_A: set(),
            PIN_B: set(),
            PIN_X: set(),
            PIN_Y: set(),
        }
        self._mouse_held_pin: int | None = None
        self._buttons: list[ButtonSpec] = []
        self._key_to_pin: dict[int, int] = {}
        self._layout_rotation: int = -1
        self._win_w: int = WINDOW_WIDTH
        self._win_h: int = WINDOW_HEIGHT
        self._grid_origin_x: int = GRID_ORIGIN_X
        self._grid_origin_y: int = GRID_ORIGIN_Y

        self._callback_queue: queue.SimpleQueue[Callable[[], None] | None] = (
            queue.SimpleQueue()
        )
        self._callback_thread: threading.Thread | None = None

    def ensure_initialized(self) -> bool:
        """Initialize Pygame window on the main thread if not headless or already quit."""
        if self._state.headless or self._state.quit_requested:
            return False
        if self._initialized:
            return True
        if threading.current_thread() is not threading.main_thread():
            return False

        pygame.init()
        pygame.display.set_caption("Unicorn HAT Mini Simulator")
        self._screen = pygame.display.set_mode((WINDOW_WIDTH, WINDOW_HEIGHT))
        self._glow_surface = _create_glow_kernel(GLOW_RADIUS + 4)
        sans_paths = (
            "/System/Library/Fonts/Avenir Next.ttc",
            "/System/Library/Fonts/HelveticaNeue.ttc",
        )
        mono_paths = (
            "/System/Library/Fonts/SFNSMono.ttf",
            "/System/Library/Fonts/Menlo.ttc",
        )
        self._font_title = _load_font(
            "SF Pro Display, Helvetica Neue, Arial",
            16,
            fallback_size=22,
            bold=True,
            font_paths=sans_paths,
        )
        self._font_btn = _load_font(
            "SF Pro Display, Helvetica Neue, Arial",
            15,
            fallback_size=21,
            bold=True,
            font_paths=sans_paths,
        )
        self._font_hint = _load_font(
            "SF Mono, Menlo, Monaco, Courier New",
            12,
            fallback_size=17,
            font_paths=mono_paths,
        )

        self._key_to_pin = {
            pygame.K_a: PIN_A,
            pygame.K_w: PIN_A,
            pygame.K_LEFT: PIN_A,
            pygame.K_b: PIN_B,
            pygame.K_s: PIN_B,
            pygame.K_RIGHT: PIN_B,
            pygame.K_x: PIN_X,
            pygame.K_UP: PIN_X,
            pygame.K_y: PIN_Y,
            pygame.K_DOWN: PIN_Y,
        }
        self._apply_rotation_layout(self._state.get_rotation())

        if self._async_callbacks:
            self._callback_thread = threading.Thread(
                target=self._callback_worker,
                name="unicorn-sim-callbacks",
                daemon=True,
            )
            self._callback_thread.start()

        self._initialized = True
        self.render()
        return True

    def _apply_rotation_layout(self, rotation: int) -> None:
        """Configure window dimensions, LED grid origin, and button layout for `rotation`."""
        if self._layout_rotation == rotation and self._screen is not None:
            return
        self._layout_rotation = rotation
        btn_w, btn_h = 54, 42

        if rotation in (90, 270):
            # Vertical handheld orientation (7 cols x 17 rows)
            self._win_w, self._win_h = 480, 940
            grid_w = (PHYSICAL_ROWS - 1) * CELL_PITCH + LED_SIZE
            grid_h = (PHYSICAL_COLS - 1) * CELL_PITCH + LED_SIZE
            self._grid_origin_x = (self._win_w - grid_w) // 2
            self._grid_origin_y = (self._win_h - grid_h) // 2 + 4

            left_x = self._grid_origin_x + 4
            right_x = self._grid_origin_x + grid_w - btn_w - 4
            top_y = self._grid_origin_y - btn_h - 32
            bottom_y = self._grid_origin_y + grid_h + 24

            if rotation == 90:
                # Board rotated 90 deg CCW: X/Y at top, A/B at bottom
                self._buttons = [
                    ButtonSpec(PIN_X, "X", "X / Up", pygame.Rect(left_x, top_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_Y, "Y", "Y / Dn", pygame.Rect(right_x, top_y, btn_w, btn_h), "left"),
                    ButtonSpec(PIN_A, "A", "A / <-", pygame.Rect(left_x, bottom_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_B, "B", "B / ->", pygame.Rect(right_x, bottom_y, btn_w, btn_h), "left"),
                ]
            else:
                # Board rotated 270 deg (90 deg CW): B/A at top, Y/X at bottom
                self._buttons = [
                    ButtonSpec(PIN_B, "B", "B / ->", pygame.Rect(left_x, top_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_A, "A", "A / <-", pygame.Rect(right_x, top_y, btn_w, btn_h), "left"),
                    ButtonSpec(PIN_Y, "Y", "Y / Dn", pygame.Rect(left_x, bottom_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_X, "X", "X / Up", pygame.Rect(right_x, bottom_y, btn_w, btn_h), "left"),
                ]
        else:
            # Landscape orientation (17 cols x 7 rows)
            self._win_w, self._win_h = WINDOW_WIDTH, WINDOW_HEIGHT
            self._grid_origin_x = GRID_ORIGIN_X
            self._grid_origin_y = GRID_ORIGIN_Y
            left_x = PCB_MARGIN_X + 34
            right_x = WINDOW_WIDTH - PCB_MARGIN_X - 34 - btn_w
            top_y = GRID_ORIGIN_Y + 14
            bottom_y = GRID_ORIGIN_Y + GRID_HEIGHT - btn_h - 14

            if rotation == 0:
                self._buttons = [
                    ButtonSpec(PIN_A, "A", "A / W", pygame.Rect(left_x, top_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_B, "B", "B / S", pygame.Rect(left_x, bottom_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_X, "X", "X / Up", pygame.Rect(right_x, top_y, btn_w, btn_h), "left"),
                    ButtonSpec(PIN_Y, "Y", "Y / Dn", pygame.Rect(right_x, bottom_y, btn_w, btn_h), "left"),
                ]
            else:
                # 180 deg upside-down landscape
                self._buttons = [
                    ButtonSpec(PIN_Y, "Y", "Y / Dn", pygame.Rect(left_x, top_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_X, "X", "X / Up", pygame.Rect(left_x, bottom_y, btn_w, btn_h), "right"),
                    ButtonSpec(PIN_B, "B", "B / S", pygame.Rect(right_x, top_y, btn_w, btn_h), "left"),
                    ButtonSpec(PIN_A, "A", "A / W", pygame.Rect(right_x, bottom_y, btn_w, btn_h), "left"),
                ]

        self._screen = pygame.display.set_mode((self._win_w, self._win_h))

    def _screen_col_row(self, px: int, py: int, rotation: int) -> tuple[int, int]:
        """Map physical buffer `(px, py)` to rendered screen grid `(col, row)`."""
        if rotation == 90:
            return py, PHYSICAL_COLS - 1 - px
        if rotation == 180:
            return PHYSICAL_COLS - 1 - px, PHYSICAL_ROWS - 1 - py
        if rotation == 270:
            return PHYSICAL_ROWS - 1 - py, px
        return px, py

    def _callback_worker(self) -> None:
        while True:
            cb = self._callback_queue.get()
            if cb is None:
                return
            try:
                cb()
            except KeyboardInterrupt:
                return

    def _dispatch_callbacks(self, callbacks: list[Callable[[], None]]) -> None:
        if not callbacks:
            return
        if self._async_callbacks:
            for cb in callbacks:
                self._callback_queue.put(cb)
        else:
            for cb in callbacks:
                cb()

    def _sync_pin_state(self, pin: int) -> None:
        pressed = bool(self._held_keys_by_pin[pin]) or (self._mouse_held_pin == pin)
        callbacks = self._state.set_button_pressed(pin, pressed)
        self._dispatch_callbacks(callbacks)

    def _pin_at_pos(self, pos: tuple[int, int]) -> int | None:
        for spec in self._buttons:
            if spec.rect.inflate(8, 8).collidepoint(pos):
                return spec.pin
        return None

    def pump_events(self) -> None:
        """Process Pygame input/window events (safe against callback re-entrancy)."""
        if not self.ensure_initialized() or self._pumping:
            return

        self._pumping = True
        try:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self._state.request_quit()
                    return
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        self._state.request_quit()
                        return
                    pin = self._key_to_pin.get(event.key)
                    if pin is not None:
                        self._held_keys_by_pin[pin].add(event.key)
                        self._sync_pin_state(pin)
                elif event.type == pygame.KEYUP:
                    pin = self._key_to_pin.get(event.key)
                    if pin is not None:
                        self._held_keys_by_pin[pin].discard(event.key)
                        self._sync_pin_state(pin)
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    pin = self._pin_at_pos(event.pos)
                    if pin is not None:
                        self._mouse_held_pin = pin
                        self._sync_pin_state(pin)
                elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                    if self._mouse_held_pin is not None:
                        prev_pin = self._mouse_held_pin
                        self._mouse_held_pin = None
                        self._sync_pin_state(prev_pin)
        finally:
            self._pumping = False

    def render(self) -> None:
        """Render the current PCB, LED display buffer, and button states."""
        if not self.ensure_initialized():
            return
        rotation = self._state.get_rotation()
        self._apply_rotation_layout(rotation)

        assert self._screen is not None
        assert self._glow_surface is not None
        assert self._font_title is not None
        assert self._font_btn is not None
        assert self._font_hint is not None

        pixels, brightness, button_states = self._state.snapshot_display()

        self._screen.fill(BG_COLOR)

        # PCB body & border
        pcb_rect = pygame.Rect(
            PCB_MARGIN_X,
            PCB_MARGIN_Y,
            self._win_w - 2 * PCB_MARGIN_X,
            self._win_h - 2 * PCB_MARGIN_Y,
        )
        pygame.draw.rect(self._screen, PCB_COLOR, pcb_rect, border_radius=24)
        pygame.draw.rect(
            self._screen, PCB_BORDER_COLOR, pcb_rect, width=2, border_radius=24
        )

        # Corner Raspberry Pi pHAT mounting holes
        hole_inset = 24
        corners = [
            (pcb_rect.left + hole_inset, pcb_rect.top + hole_inset),
            (pcb_rect.right - hole_inset, pcb_rect.top + hole_inset),
            (pcb_rect.left + hole_inset, pcb_rect.bottom - hole_inset),
            (pcb_rect.right - hole_inset, pcb_rect.bottom - hole_inset),
        ]
        for cx, cy in corners:
            pygame.draw.circle(self._screen, MOUNT_RING_COLOR, (cx, cy), 13)
            pygame.draw.circle(self._screen, MOUNT_HOLE_COLOR, (cx, cy), 8)

        # Silkscreen header & footer hints
        title_surf = self._font_title.render("UNICORN HAT MINI", True, TEXT_PRIMARY)
        self._screen.blit(
            title_surf,
            (self._win_w // 2 - title_surf.get_width() // 2, pcb_rect.top + 18),
        )

        if rotation in (90, 270):
            footer = f"7x17 ({rotation} deg) | Arrows / ABXY | Esc: Quit"
        else:
            footer = (
                f"17x7 RGB  |  Brightness: {brightness:.2f}  |  "
                "Keys: [A/W] [B/S]  [X/Up] [Y/Dn]  |  Click buttons  |  Esc: Quit"
            )
        footer_surf = self._font_hint.render(footer, True, TEXT_MUTED)
        self._screen.blit(
            footer_surf,
            (self._win_w // 2 - footer_surf.get_width() // 2, pcb_rect.bottom - 28),
        )

        # LED matrix: smooth additive bloom layer first, then crisp SMD packages
        glow_half = self._glow_surface.get_width() // 2
        for px in range(PHYSICAL_COLS):
            for py in range(PHYSICAL_ROWS):
                raw_rgb = pixels[px][py]
                lit_rgb = _apply_perceptual_brightness(raw_rgb, brightness)
                if lit_rgb != (0, 0, 0):
                    sc, sr = self._screen_col_row(px, py, rotation)
                    cell_x = self._grid_origin_x + sc * CELL_PITCH
                    cell_y = self._grid_origin_y + sr * CELL_PITCH
                    cx = cell_x + LED_SIZE // 2
                    cy = cell_y + LED_SIZE // 2
                    tinted = self._glow_surface.copy()
                    tinted.fill(lit_rgb, special_flags=pygame.BLEND_RGB_MULT)
                    self._screen.blit(
                        tinted,
                        (cx - glow_half, cy - glow_half),
                        special_flags=pygame.BLEND_RGB_ADD,
                    )

        for px in range(PHYSICAL_COLS):
            for py in range(PHYSICAL_ROWS):
                raw_rgb = pixels[px][py]
                lit_rgb = _apply_perceptual_brightness(raw_rgb, brightness)
                sc, sr = self._screen_col_row(px, py, rotation)
                cell_x = self._grid_origin_x + sc * CELL_PITCH
                cell_y = self._grid_origin_y + sr * CELL_PITCH
                led_rect = pygame.Rect(cell_x, cell_y, LED_SIZE, LED_SIZE)

                if lit_rgb == (0, 0, 0):
                    pygame.draw.rect(
                        self._screen, LED_OFF_COLOR, led_rect, border_radius=LED_RADIUS
                    )
                    pygame.draw.rect(
                        self._screen,
                        LED_BEZEL_COLOR,
                        led_rect,
                        width=1,
                        border_radius=LED_RADIUS,
                    )
                else:
                    pkg_rgb = (
                        max(LED_OFF_COLOR[0], lit_rgb[0]),
                        max(LED_OFF_COLOR[1], lit_rgb[1]),
                        max(LED_OFF_COLOR[2], lit_rgb[2]),
                    )
                    pygame.draw.rect(
                        self._screen, pkg_rgb, led_rect, border_radius=LED_RADIUS
                    )
                    if max(lit_rgb) > 48:
                        # Subtle hot-spot highlight at LED center
                        hot = (
                            min(255, pkg_rgb[0] + 45),
                            min(255, pkg_rgb[1] + 45),
                            min(255, pkg_rgb[2] + 45),
                        )
                        inner = led_rect.inflate(-10, -10)
                        pygame.draw.rect(self._screen, hot, inner, border_radius=3)

        # Tactile buttons A, B, X, Y
        for spec in self._buttons:
            is_down = button_states.get(spec.pin, False)
            housing_color = (165, 174, 190) if not is_down else ACCENT_PRESSED
            cap_color = (30, 34, 42) if not is_down else (18, 56, 82)

            # Metallic switch housing + solder pads
            pad_top = pygame.Rect(spec.rect.centerx - 16, spec.rect.top - 3, 32, 4)
            pad_bot = pygame.Rect(spec.rect.centerx - 16, spec.rect.bottom - 1, 32, 4)
            pygame.draw.rect(self._screen, MOUNT_RING_COLOR, pad_top, border_radius=2)
            pygame.draw.rect(self._screen, MOUNT_RING_COLOR, pad_bot, border_radius=2)

            pygame.draw.rect(
                self._screen, housing_color, spec.rect, border_radius=8
            )
            pygame.draw.rect(
                self._screen, (88, 96, 112), spec.rect, width=2, border_radius=8
            )

            cap_radius = 12 if not is_down else 11
            pygame.draw.circle(
                self._screen, cap_color, spec.rect.center, cap_radius
            )
            if is_down:
                pygame.draw.circle(
                    self._screen, ACCENT_PRESSED, spec.rect.center, cap_radius, width=2
                )

            # Silkscreen label + key hint
            lbl_color = ACCENT_PRESSED if is_down else TEXT_PRIMARY
            lbl_surf = self._font_btn.render(spec.label, True, lbl_color)
            hint_surf = self._font_hint.render(spec.hint, True, TEXT_MUTED)

            if spec.label_side == "right":
                lx = spec.rect.left - lbl_surf.get_width() - 8
            else:
                lx = spec.rect.right + 8
            ly = spec.rect.centery - lbl_surf.get_height() // 2
            self._screen.blit(lbl_surf, (lx, ly))

            hx = spec.rect.centerx - hint_surf.get_width() // 2
            hy = spec.rect.bottom + 7
            self._screen.blit(hint_surf, (hx, hy))

        pygame.display.flip()

    def pump_and_render(self) -> None:
        """Pump events, close cleanly if requested, and render a frame."""
        if self._state.headless or self._state.runner_active:
            self._state.check_interrupted()
            return
        if self._state.quit_requested:
            self.close()
            self._state.check_interrupted()
            return
        self.pump_events()
        if self._state.quit_requested:
            self.close()
            self._state.check_interrupted()
            return
        self.render()

    def close(self) -> None:
        if self._async_callbacks:
            self._callback_queue.put(None)
        if self._initialized:
            pygame.quit()
            self._initialized = False
            self._screen = None
            self._layout_rotation = -1


_GLOBAL_RENDERER: SimulatorRenderer | None = None


def get_renderer() -> SimulatorRenderer:
    global _GLOBAL_RENDERER
    if _GLOBAL_RENDERER is None:
        _GLOBAL_RENDERER = SimulatorRenderer()
    return _GLOBAL_RENDERER
