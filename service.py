from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

import servicemanager
import win32event
import win32service
import win32serviceutil

from main import run_pipeline
from src.config import load_config

CONFIG_ENV_VAR = "STARFISH_ENERGY_CONFIG"
DEFAULT_CONFIG_NAME = "config.toml"
DEFAULT_POLL_SECONDS = 300


def _install_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resolve_config_path() -> Path:
    env_val = os.environ.get(CONFIG_ENV_VAR)
    if env_val:
        return Path(env_val)
    return _install_dir() / DEFAULT_CONFIG_NAME


class StarfishEnergyService(win32serviceutil.ServiceFramework):
    _svc_name_ = "StarfishEnergyPipeline"
    _svc_display_name_ = "Starfish Energy Data Pipeline"
    _svc_description_ = "Polls NEMweb DispatchIS and writes SA1 values to PI Web API on an interval."

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        self.stop_event = win32event.CreateEvent(None, 0, 0, None)
        self.running = True

    def SvcStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        self.running = False
        win32event.SetEvent(self.stop_event)

    def SvcDoRun(self):
        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STARTED,
            (self._svc_name_, ""),
        )
        try:
            self._main_loop()
        except Exception:
            servicemanager.LogErrorMsg(f"{self._svc_name_} crashed:\n{traceback.format_exc()}")
            raise

    def _main_loop(self) -> None:
        config_path = resolve_config_path()
        if not config_path.exists():
            servicemanager.LogErrorMsg(
                f"Config file not found at '{config_path}'. Set {CONFIG_ENV_VAR} "
                "or place a config.toml next to the service exe. Stopping."
            )
            return

        cfg = load_config(config_path)
        poll_ms = max(1, int(getattr(cfg.app, "poll_interval_seconds", DEFAULT_POLL_SECONDS))) * 1000

        while self.running:
            try:
                run_pipeline(cfg, console_sink=False)
            except Exception:
                servicemanager.LogErrorMsg(f"Pipeline iteration failed:\n{traceback.format_exc()}")

            rc = win32event.WaitForSingleObject(self.stop_event, poll_ms)
            if rc == win32event.WAIT_OBJECT_0:
                break

        servicemanager.LogMsg(
            servicemanager.EVENTLOG_INFORMATION_TYPE,
            servicemanager.PYS_SERVICE_STOPPED,
            (self._svc_name_, ""),
        )


def init():
    if len(sys.argv) == 1:
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(StarfishEnergyService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        win32serviceutil.HandleCommandLine(StarfishEnergyService)


if __name__ == "__main__":
    init()
