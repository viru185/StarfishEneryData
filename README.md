# WF PI Pipeline

A runnable Python project that:

1. Loads configuration from `--config`.
2. Fetches the latest `DispatchIS_Reports` ZIP from NEMweb.
3. Extracts `DISPATCHREGIONSUM` and `DISPATCHPRICE`.
4. Filters to `SA1` and `INTERVENTION = 0` when present.
5. Joins the two tables on `SETTLEMENTDATE` and `REGIONID`.
6. Pushes the mapped values to PI Web API tags.
7. Writes logs with `loguru`.
8. Stores raw, staged, processed, and error artifacts on disk.

## Install

```bash
pip install -r requirements.txt
```

## Run

```bash
python -m wf_pi_pipeline --config config.toml
```

## PyInstaller

Example:

```bash
pyinstaller --onefile --name wf-pi-pipeline wf_pi_pipeline/__main__.py
```

On Windows, you can ship the EXE with a `config.toml` file and run:

```bash
wf-pi-pipeline.exe --config C:\path\to\config.toml
```

## What it writes

The pipeline is designed to work from the live AEMO NEMweb `DispatchIS_Reports` feed, which your research document identifies as the authoritative current source, and it expects the `DISPATCHREGIONSUM`/`DISPATCHPRICE` split and the SA1/INTERVENTION filters described there. See the provided research note for the data-source rationale. fileciteturn1file7L1-L8 fileciteturn1file1L1-L11

## Notes

- `point_path_template` assumes point names are PI point names and resolves them by path.
- If your PI tags live on a different server or need a different lookup method, adjust `pi_web_api.py`.
- The parser is tolerant of small schema variations in the DispatchIS CSV layout.
