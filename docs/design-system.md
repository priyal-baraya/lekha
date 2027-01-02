# Design system

Lekha is a calm, light analytics tool for an independent bookshop. The identity is **the headline bar**: in Devanagari, letters hang from a line across their tops, and Lekha's logo, लेखा, lets that line run on in crimson. One highlight colour (Manuscript Crimson) on warm off-white paper, Newsreader headings, Inter text and Indian number formats; usability comes from one job per page, plain words and very little text. The layout was approved on the design canvas on 12 November 2026 and the brand on 4 December 2026 (the "Brand directions" row of that canvas; direction C).

**Where things live**

| What | File |
|---|---|
| Theme (colours, fonts, radius, borders, chart colours) | `.streamlit/config.toml` |
| Tokens and styles Streamlit has no setting for | `ui/styles.css` (`:root` holds every token) |
| Functions that write the styled page pieces | `ui/components.py` |
| The Insights chart | `ui/charts.py` |
| The approved designs | The "Lekha redesign" canvas, one artboard per page and state; the brand is the "Brand C" artboards |
| The logo's symbol (app corner, browser tab) | `ui/lekha-symbol.svg` |

## Principles

- **One job per page.** Overview is today and what to do; Sales is the till; Books is the catalogue; Inventory is stock; Insights is trends; Team and Settings are the shop's people and setup.
- **Headings and numbers.** No line under page titles or card headings; no label above a heading. A line stays only when it says something the screen doesn't (for example "Shown once. Works once, for 7 days." under a new invite code).
- **Say it in words.** Overview and Insights open with one sentence built from the figures by fixed rules (`services/sentences.py`), never invented. Status is a word and a small icon in ink ("Low", "Out of stock", "Doing well"), never a colour.
- **Fair comparisons.** A figure is compared only with a like period, and the earlier figure is named ("12% more than ₹43,080"). With nothing fair to compare against, no change is shown.
- **Nothing fake.** Real data only; empty states say what's missing instead of showing invented examples.

## Logo

**लेखा hanging from a crimson bar**, with the name "Lekha" under it. Lekha means a record or an account, and the bar is the line Devanagari letters hang from, run on past the word.

- **Lettering:** Noto Serif Devanagari 600. Its ख (kh) is one joined letter; in fonts that split it (Tiro Devanagari, for example) the word reads as "lerva".
- **One stroke, one drawing:** the bar fully covers the word's own top line, so the two read as a single stroke, never two lines, and the े rises above it, never cut off. The bar and the word are one picture, `ui/lekha-logo.svg`, with the letters' outlines taken from the font, so they can't come apart. Don't set the logo as text: browsers place text by a font's measurements, and not always the same font's.
- **Hindi only in the logo.** Everything else is English.
- **Symbol:** the bar with one stroke hanging from it (from the last letter, ा), in a crimson square: the app's corner and the browser tab (`ui/lekha-symbol.svg`).

## Colour

**One highlight colour, Manuscript Crimson.** Everything else is ink and warm off-white paper. No green, amber, red, teal or blue anywhere, status included; `tests/test_security.py` fails if a colour outside this set appears in the theme, the stylesheet or the chart code. No pure white either: it was too bright.

| Token | Hex | Use |
|---|---|---|
| Manuscript Crimson `--lekha-crimson` | `#791A24` | The only accent: actions, links, the current page, the bar, the latest bar in a chart, focus outlines |
| Crimson 50 `--lekha-crimson-50` | `#F6E8E4` | Selected backgrounds (the first step's number, the chosen option in a group of buttons) |
| Paper `--lekha-paper` | `#F2EEE6` | Page background; light text and bars on crimson |
| Card `--lekha-porcelain` | `#F8F6F1` | Cards, figure strips, fields |
| Field `--lekha-field` | `#FBFAF6` | Inside text fields; the invite code |
| Lines `--lekha-parchment` | `#DDD5CA` | Card edges, row dividers, chart grid lines |
| Tint `--lekha-tint` | `#E7E1D8` | Status tags and messages |
| Border `--lekha-border` | `#8C7A68` | Field outlines and table header rules (they must reach 3:1, WCAG 1.4.11) |
| Ink `--lekha-ink` | `#1E1916` | Text, headings, status |
| Secondary Text `--lekha-ink-secondary` | `#67554A` | Labels, notes, axis text |

**Status** is a word and an icon, both in ink, on the tint, in one style for every kind: a tick for "In stock" and "Doing well", a triangle for "Low" and "Worth a look", a minus in a circle for "Out of stock", an "i" for "To keep in mind". The Staff tag is a plain tag. Tags have 4px corners, never pill-shaped. The icons are drawn by the stylesheet (`.lekha-status--*` in `ui/styles.css`), because Streamlit strips SVG from HTML blocks. Messages after saving, warnings and errors (`st.success`, `st.warning`, `st.error`, `st.info`) are all ink on the tint: the words say what happened. Better or worse figures ("12% more") are said in words and by the arrow, in ink.

**Chart colours:** every bar in every chart is crimson, one shade: no lighter red for earlier weeks or for the genres not chosen. The latest and best bars are told apart by their amount labels; the week still running is a dashed crimson outline; choosing a genre quietens the other genres' words, not their bars. Should a chart ever need several series, the next ones are ink greys (`chartCategoricalColors` in `config.toml`), never another red.

### Measured contrast (WCAG 2.2 AA: 4.5:1 for text, 3:1 for large text and UI parts)

| Pair | Ratio |
|---|---|
| Ink on Paper / on Card / on Tint | 15.05 / 16.12 / 13.40 |
| Secondary Text on Paper / on Card / on Tint | 6.10 / 6.54 / 5.43 |
| Muted text on Paper / on Card | 4.60 / 4.92 |
| Crimson on Paper / on Card / on Crimson 50 | 9.14 / 9.79 / 8.85 |
| Paper text on Crimson (buttons, the logo on crimson) | 9.14 |
| Border on Paper / on Card (UI outline) | 3.56 / 3.81 |
| Chart bars (crimson) on Card (graphic) | 9.79 |

## Typography

Newsreader and Inter load from Google Fonts through `config.toml`, with system fallbacks; the logo is a drawing (`ui/lekha-logo.svg`), so it needs no font. Every font used has its own ₹ sign (checked: some refined sans-serifs, such as Instrument Sans, borrow it from another font).

| Style | Size | Font |
|---|---|---|
| Page title | 32px | Newsreader 600 |
| Summary sentence (Overview, Insights) | 28px | Newsreader 500 |
| Section title ("What the numbers suggest") | 24px | Newsreader 600 |
| Card heading | 20px | Newsreader 600 |
| Figure value | 30px (22px when it's words, "No sales yet") | Newsreader 500 |
| Body | 15–16px | Inter 400 |
| Labels, notes, table headers | 13–14px | Inter 400/500/600 |
| Invite code | 20px, letter-spaced | Consolas (monospace, so 0 and O differ) |
| The logo's Devanagari | 88px on the sign-in page, a little smaller on phones | Noto Serif Devanagari 600, as a drawing |

Amounts use Indian grouping (₹1,25,000), whole rupees in figures and sentences, paise in tables. The chart axis shortens them: ₹5k, ₹50k, ₹1L.

## Spacing

Every gap uses one of six tokens in `ui/styles.css`: 4, 8, 16, 24, 40 and 64px (`--lekha-space-1` to `-6`). Streamlit adds 16px between elements, so:

- a page title sits **32px** above the first card or tab row (16px margin + 16px gap), as on the canvas;
- cards have 24px padding and sit 16px apart;
- a short hint under a field (such as "Used for new books") is pulled up to sit just under it;
- side-by-side cards are as tall as their own content.

## Shape and layout

- **Corners:** 6px everywhere (`baseRadius` in `config.toml`, `--lekha-radius`); tags 4px. Chart bars round only their top corners.
- **Cards** are `st.container(key="lekha_card_…")`, styled by their key. Figures sit in one connected strip, not separate cards.
- **Navigation** is at the top: the five daily pages, then the account menu (Team, Settings, Switch shop, Start or join a shop, Sign out).
- **Phones (under 640px):** cards stack; tables with a phone version switch to a list (the reorder list, books, best sellers); other wide tables scroll sideways; Overview shows today, the last 30 days and what to reorder.

## Accessibility

- Every page has its own tab title ("Books · Lekha"), one h1 and headings in order.
- Keyboard focus is always visible: a 2px crimson outline on links, buttons, text fields, number fields and dropdowns (Streamlit's own cue is a 1px border).
- Every control has a name; every image has alt text (covers are decorative, `alt=""`); tables use real header cells.
- Status is always a word. The chart's running period is a dashed outline, not just a lighter colour, and its numbers are available as a table.
- Motion is limited to a slight press on buttons, switched off when the system asks for reduced motion.

## Charts (`ui/charts.py`)

One chart, on Insights: revenue by day, week or month, chosen from the period's length.
- One series, one hue. The latest finished bar is crimson; earlier bars are lighter; the bar still running is a dashed outline marked "so far".
- Only the bars that matter are labelled: the best, the latest finished and the running one.
- Every bar has a tooltip; the chart has alt text; "Show as a table" gives the numbers.
- Revenue by genre is drawn as HTML bars (`genre_bars_html`), each with its amount and share written beside it.

## Components (`ui/components.py`)

| Function | What it draws |
|---|---|
| `load_styles()` | Adds `styles.css` to the page. Called once in `app.py` |
| `page_header(title)` | A page's title (its only h1) |
| `summary_header(date_line, sentence)` | Overview's and Insights' opening: the dates, then the sentence as the h1 |
| `card_heading(title, line="")` | A card's h2, and a line under it only when needed |
| `figure_strip([Figure…])` | Connected figures; a missing value shows "—" and is read as "No data yet" |
| `status_html(kind, text)` / `stock_status_html(...)` | A status in words: In stock, Low, Out of stock |
| `data_table_html(...)` / `book_cell_html(...)` | Plain tables; a book's cover (or its letter) beside title and author |
| `book_rows_html(...)` / `book_list_html(...)` | The phone versions of book tables |
| `shelf_html(...)` | Overview's "Selling well" covers |
| `step_html(...)` | A first-run step |
| `genre_bars_html(...)` | Insights' revenue by genre |
| `observation_html(...)` | A finding card: its tone in words, title, evidence and what to try |
| `progress_html(...)` | Progress towards two weeks of sales, announced to screen readers |
| `flash(...)` / `show_flash()` | A message that survives the reload after saving |
| `show_errors(...)` | One box listing every problem with a form |
| `wordmark(...)` / `or_divider()` | Sign in's wordmark, and the "or" between ways to sign in |
