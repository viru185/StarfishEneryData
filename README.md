# Starfish Energy Data PI Pipeline

A runnable Python project that:

1. Loads configuration from `--config`.
2. Fetches the latest `DispatchIS_Reports` ZIP from NEMweb.
3. Extracts `DISPATCHREGIONSUM` and `DISPATCHPRICE`.
4. Filters to `SA1` and `INTERVENTION = 0` when present.
5. Joins the two tables on `SETTLEMENTDATE` and `REGIONID`.
6. Pushes the mapped values to PI Web API tags.
7. Writes logs with `loguru`.

## Install

```bash
uv sync
```

## Run

```bash
uv run main.py --config config.toml
```

## PyInstaller

Example:

```bash
uv run pyinstaller --clean starfish-energy.spec
```

On Windows, you can ship the EXE with a `config.toml` file and run:

```bash
starfish-energy.exe --config C:\path\to\config.toml
```

## Windows Service

`starfish-energy.spec` also builds `Starfish-Energy-Service-{version}.exe`, a native Windows Service that loops the pipeline internally (default every `poll_interval_seconds`, 300s) instead of relying on Task Scheduler to invoke a one-shot exe. `pywin32` is now a runtime dependency and is pulled in by `uv sync`.

### Deploy

1. Copy `Starfish-Energy-Service-{version}.exe` and a `config.toml` (based on `config.example.toml`) into the same folder, e.g. `C:\Program Files\StarfishEnergy\`.
2. `output_dir`/`log_path` in `config.toml` may be relative — they're resolved against the config file's own folder, not the process's working directory, so they work correctly even though the Service Control Manager runs services with a `System32` working directory.
3. By default the service looks for `config.toml` next to its own exe. To point it elsewhere, set a machine-wide environment variable `STARFISH_ENERGY_CONFIG` to the full path of the config file instead.
4. Set `[app] poll_interval_seconds` to control how often it polls (default `300`).

### Install / manage (run from an elevated/Administrator prompt)

```bash
# Foreground smoke test first — confirms config loads and one poll/write cycle succeeds
Starfish-Energy-Service-{version}.exe debug

# Once the smoke test looks good:
Starfish-Energy-Service-{version}.exe install
Starfish-Energy-Service-{version}.exe start
Starfish-Energy-Service-{version}.exe stop
Starfish-Energy-Service-{version}.exe remove
```

You can also manage it via `services.msc` or `net start/stop StarfishEnergyPipeline` once installed.

**Once the service is confirmed running, disable/delete the old Task Scheduler task** for the one-shot exe — otherwise both will write to PI Web API at the same time.

### Troubleshooting

- Check Event Viewer → Windows Logs → Application, source `StarfishEnergyPipeline`, for start/stop/crash messages (the formatted description may show as "cannot be found" — the raw message text is still visible under the Details tab).
- Check the configured `log_path` file for pipeline-level detail (set `[logging] level = "DEBUG"` for more detail, including parsed records).
- If the frozen exe won't install or start after troubleshooting, you can fall back to registering the service against a plain Python interpreter instead: `uv sync`, then `python.exe service.py install` from the project's venv on the target machine.

## What it writes

The pipeline is designed to work from the live AEMO NEMweb `DispatchIS_Reports` feed, which your research document identifies as the authoritative current source, and it expects the `DISPATCHREGIONSUM`/`DISPATCHPRICE` split and the SA1/INTERVENTION filters described there. See the provided research note for the data-source rationale. fileciteturn1file7L1-L8 fileciteturn1file1L1-L11

## Notes

- `point_path_template` assumes point names are PI point names and resolves them by path.
- If your PI tags live on a different server or need a different lookup method, adjust `pi_web_api.py`.
- The parser is tolerant of small schema variations in the DispatchIS CSV layout.
