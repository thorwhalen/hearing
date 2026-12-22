# About this build

This documentation was built on **2026-12-22 19:42 UTC** from commit de177aa on branch main, for **hearing 0.0.25** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.25) is behind the latest release on PyPI (0.0.26): `pip install hearing` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | de177aac2373b33104ef0afe901c1d0835948edf |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 51151943029                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | de177aac2373b33104ef0afe901c1d0835948edf (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                           |
|---------------|---------------------------|
| theme         | auto (Sphinx theme furo)  |
| accent        | #4d4b9e                   |
| api_generator | autosummary               |
| ignore        | tests/, scrap/, examples/ |
| agent_outputs | true                      |
| aggregates    | md                        |
| ai_artifacts  | true                      |

## Package on PyPI

Latest release: 0.0.26, newer than the documented version (0.0.25).

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout de177aac2373b33104ef0afe901c1d0835948edf
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
