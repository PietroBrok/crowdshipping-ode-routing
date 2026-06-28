# Cleanup notes

This repository was cleaned and reorganized from the original university project folder.

## Kept

- final exact Gurobi implementation;
- final Greedy + 2-opt heuristic implementation;
- one easy JSON instance;
- one hard JSON instance;
- final instance visualizations;
- concise Markdown documentation.

## Removed

- old notebooks and intermediate experiments;
- draft Python versions;
- debug `.lp` and `.ilp` files;
- generated solver solutions;
- temporary Word files;
- thesis/report `.docx` files;
- PowerPoint presentation;
- reference PDF paper;
- duplicated or obsolete instances.

## Code adjustments

The original final scripts were preserved in logic but cleaned for repository use:

- file names were changed to descriptive English names;
- hardcoded local Windows paths were removed;
- CLI arguments were added for selecting the input instance;
- time-window checks can be disabled from the command line;
- Gurobi debug outputs are written to `outputs/`;
- syntax was checked with `py_compile`;
- the heuristic was run successfully on both final JSON instances.
