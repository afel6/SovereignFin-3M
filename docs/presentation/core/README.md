# Core presentation

Open `slides.md` with Marp for VS Code, or build it as described below. Each slide's speaker notes name the files its numbers come from.

## Run sheet

The talk has a strict limit of 10 minutes; going over counts as unsuccessful. Present the 10 main slides, then stop at the "Backup (not presented)" divider: the slides after it answer questions only. Each main slide's speaker notes start with its time and the words to say.

| # | Slide | Time |
|---|---|---|
| 1 | SovereignFin-3M: the problem | 0:45 |
| 2 | System overview | 0:40 |
| 3 | Requirements and use cases | 0:35 |
| 4 | Analysis models: Level 0 data flow diagram | 0:35 |
| 5 | Design: class diagram of the question-answering graph | 0:35 |
| 6 | Design: one question in sequence | 0:40 |
| 7 | Technical architecture | 0:40 |
| 8 | Alternatives and the weighted decision matrix | 0:45 |
| 9 | Value: NPV, ROI, payback and how far they move | 0:45 |
| 10 | Live demo | 3:00 |

Slides 1 to 9 take 6:00 and the demo 3:00 (Overview 0:30, Exceptions 0:40, Knowledge graph 0:50, Ask 0:40, wrap-up 0:20): 9:00 in all, with 1:00 to spare. The demo uses the finance Console at <https://afel6.github.io/SovereignFin-3M/finance/>, which needs no server; if the network fails, play the demo part of the submitted video.

## Build

From this folder (the slides show local images, which the export blocks without `--allow-local-files`):

```bash
npx @marp-team/marp-cli slides.md --pdf --allow-local-files -o slides.pdf
npx @marp-team/marp-cli slides.md --pptx --allow-local-files -o slides.pptx
```

The PowerPoint file carries the speaker notes as presenter notes. The built files are not committed.
