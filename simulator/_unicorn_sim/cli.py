"""CLI runner (`unicorn-sim`) keeping Pygame on the macOS main thread at 60 FPS."""

from __future__ import annotations

import argparse
import os
import runpy
import sys
import threading
import traceback
from pathlib import Path

import pygame

from _unicorn_sim.renderer import SimulatorRenderer
from _unicorn_sim.state import get_state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="unicorn-sim",
        description=(
            "Run a Unicorn HAT Mini Python script inside a responsive 60 FPS "
            "Pygame simulator window (ideal on macOS for scripts that sleep or "
            "wait on button callbacks)."
        ),
    )
    parser.add_argument("script", help="Path to the Python script to run")
    parser.add_argument(
        "script_args",
        nargs=argparse.REMAINDER,
        help="Optional arguments forwarded to the target script",
    )
    args = parser.parse_args(argv)

    script_path = Path(args.script).resolve()
    if not script_path.is_file():
        print(f"Error: script not found: {args.script}", file=sys.stderr)
        return 1

    state = get_state()
    state.runner_active = True
    renderer = SimulatorRenderer(state=state, async_callbacks=True)
    renderer.ensure_initialized()

    worker_error: list[BaseException] = []
    worker_done = threading.Event()

    def _run_script() -> None:
        repo_root = script_path.parent.parent
        if (repo_root / "games").is_dir() and str(repo_root) not in sys.path:
            sys.path.insert(0, str(repo_root))
        script_dir = str(script_path.parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        sys.argv = [str(script_path), *args.script_args]
        try:
            runpy.run_path(str(script_path), run_name="__main__")
        except KeyboardInterrupt:
            pass
        except SystemExit as exc:
            if exc.code not in (None, 0):
                worker_error.append(exc)
        except BaseException as exc:
            traceback.print_exc()
            worker_error.append(exc)
        finally:
            worker_done.set()

    worker = threading.Thread(
        target=_run_script,
        name="unicorn-sim-script",
        daemon=True,
    )
    worker.start()

    clock = pygame.time.Clock()
    try:
        while not state.quit_requested and not worker_done.is_set():
            renderer.pump_events()
            if state.quit_requested:
                break
            renderer.render()
            if not state.headless:
                clock.tick(60)
            else:
                worker_done.wait(timeout=0.016)
    except KeyboardInterrupt:
        state.request_quit()
    finally:
        state.request_quit()
        worker.join(timeout=0.5)
        renderer.close()

    if worker_error:
        err = worker_error[0]
        if isinstance(err, SystemExit) and isinstance(err.code, int):
            return err.code
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
