# About this build

This documentation was built on **2026-12-23 15:14 UTC** from commit cb42c0e on branch main, for **hearing 0.0.29** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.29) is behind the latest release on PyPI (0.0.30): `pip install hearing` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | cb42c0ed49768891ad92a063d1517b9851781ea4 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 51365598801                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | cb42c0ed49768891ad92a063d1517b9851781ea4 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.27  |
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

Latest release: 0.0.30, newer than the documented version (0.0.29).

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout cb42c0ed49768891ad92a063d1517b9851781ea4
pip install "epythet==0.2.27"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
