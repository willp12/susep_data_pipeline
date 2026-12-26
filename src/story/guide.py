"""How to write a slide, for the system prompt of the agent.

It can't live in the tools' own descriptions: Claude Code cuts those at 2,048
characters, and the list of charts alone is longer than that.
"""

from __future__ import annotations

from src.story.draft import ClosingDraft, SlideDraft, describe
from src.story.formats import HELP

GUIDE = f"""\
**Numbers are never typed.** In any text, point to a query cell:

- `{{q3.total:bi1}}`: query 3 has a single row.
- `{{q3[Automóvel].premio:bi1}}`: the row whose first column is Automóvel.
- `{{q3[Automóvel|3T26].premio}}`: the row identified by its first two columns.
- `{{q3[last].bruta:pct1}}`, `{{q3[first].bruta:pct1}}`: the last and the first row.
- `{{=5}}`, `{{=0.5:pct0}}`: a number that isn't data, such as a threshold you chose or the code \
of a ramo.

Formats: {HELP}.

After a verb of change, point to the change itself: "caiu {{q3.var:abs pct1}}" is refused unless \
`q3.var` is negative, and "subiu de {{a}} para {{b}}" unless b is larger. Text accepts **bold**.

`submit_slide` takes a Slide, and `close_deck` takes a Closing:

```ts
{describe(SlideDraft)}
```

```ts
{describe(ClosingDraft)}
```"""
