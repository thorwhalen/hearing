# About this build

This documentation was built on **2026-12-23 11:59 UTC** from commit cda7e71 on branch main, for **hearing 0.0.27** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | cda7e717a23a92497816bb4f902db923c4212f86 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/thorwhalen/hearing    |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | thorwhalen/hearing                                                            |
| Run          | 51326419854                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | cda7e717a23a92497816bb4f902db923c4212f86 (in the history of the built commit) |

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

Latest release: 0.0.27, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/thorwhalen/hearing && cd hearing
git checkout cda7e717a23a92497816bb4f902db923c4212f86
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
