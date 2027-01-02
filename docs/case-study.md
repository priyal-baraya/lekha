# Lekha: a case study

*An inventory and sales insights tool for independent bookstores.*
*Python · SQLite · SQL · pandas · Streamlit · Altair · pytest · Open Library*

> **The app holds only real data:** books found on Open Library (or typed in), and prices, stock and sales entered by the owner. Nothing is invented or pre-filled. The results in section 7 come from a small **fictional test dataset** that exists only inside the automated tests, to prove the calculations are correct. They are not business findings.

---

## 1. The problem

A small independent bookstore often tracks stock and sales in spreadsheets or on paper. That makes ordinary questions hard to answer with confidence:

- Which books and genres actually sell?
- What is running low, and what hasn't moved?
- Did revenue go up or down this month?
- Was that stock count wrong because of theft, damage, or a typing mistake?

The data exists, but it isn't trustworthy enough, or summarised enough, to support decisions.

## 2. The user

The owner or manager of one small shop: knows their books and readers well, isn't a data specialist, has little time, and needs to trust a number before acting on it. That shaped two principles: **every figure must be checkable**, and **every suggestion must state its limits**.

A second user arrived later: **staff** at the till, who need to sell and add books quickly, but not to change prices, correct stock or see the shop's margins.

## 3. Requirements

| Need | Requirement |
|---|---|
| Find and maintain books | Find real books by ISBN or title; search, filter, sort, add and edit, with clear validation |
| Record sales | Several books per sale; stock reduced exactly once; nothing half-saved |
| Fix mistakes | Cancel a sale (stock returned exactly once); correct stock with a recorded reason |
| See what's happening | Revenue, copies, transactions, trends, genres, best sellers, unsold books, for any period |
| Act on it, carefully | Plain-language observations with evidence and limits |
| Several people, several shops | Sign in with a password or Google; owners invite staff; each person sees only their own shops; staff limited to day-to-day work; who did what is recorded |
| Honesty | Nothing invented: real book details, owner-entered prices and stock, recorded sales only; revenue never called profit; partial periods marked; small samples flagged |

## 4. Data model

Each shop has its own SQLite file with five tables (`sql/schema.sql`); a separate `accounts.db` holds people, shops, roles and invite codes (`sql/accounts_schema.sql`):

```
books 1 ───< sale_items >─── 1 sales ─── 0..1 sale_cancellations
  1
  └──< stock_adjustments
```

| Decision | Why |
|---|---|
| `sales` and `sale_items` separate | One visit can include several books; each fact is stored once, and **transactions** (rows in `sales`) stay distinct from **copies sold** (sum of quantities) |
| Price stored on each sale line | Prices change; past revenue must not change with them |
| Money in whole **paise** | Binary floats lose money: `int(19.99 * 100)` is 1998. Conversion uses `Decimal` |
| Sale totals calculated, not stored | A stored total is a second copy of the truth that could disagree |
| Sales cancelled, never deleted | Deleting erases evidence; analytics count only `completed` sales |
| `sale_cancellations.sale_id` is the **primary key** | The database itself refuses a second cancellation |
| `STRICT` tables, `CHECK`, `UNIQUE`, foreign keys, `PRAGMA foreign_keys = ON` | The database refuses bad data even if application code has a bug. A test showed that without the PRAGMA, a sale line for a non-existent book was accepted |
| **One file per shop** instead of a `shop_id` column | With a column, every query, forever, must remember `WHERE shop_id = ?`, and one slip shows a shop another shop's sales. Separate files leave nothing to forget, and the tested analytics SQL didn't change |

## 5. Features and technical design

**Layers.** Pages (`views/`) only display; rules live in `services/` (plain Python) and are tested without a browser; one function in `database.py` opens every connection with the right settings.

**Recording a sale, in one transaction:**

```sql
-- for each book in the basket; zero rows changed = not enough stock
UPDATE books
SET stock_quantity = stock_quantity - :quantity
WHERE book_id = :book_id AND stock_quantity >= :quantity
```

The check and the change happen in one statement, so nothing can slip in between "is there enough?" and "take it". Any problem raises an error inside `with conn:`, which rolls back everything, including stock already reduced for earlier lines.

**Stock corrections** record before/after counts and a reason, and only apply if the stock still matches the number shown on screen (`… AND stock_quantity = <shown>`), so a stale page or a double click can't apply a correction twice.

**Real books from Open Library.** The owner looks a book up by ISBN (one exact edition) or searches by title or author (works across editions). Open Library is free, open and edited by volunteers, so it's usually right but not always: a search for *The God of Small Things* also returns study guides, translations and one record crediting the wrong author. So Lekha only **pre-fills** the add form, and the owner checks it. Two rules keep the data honest:
- **Edition facts** (publisher, year) are saved only from an ISBN match, because a title search describes the book in general, not the copy in hand.
- **Stock** is never guessed: only the shop knows it. **Prices** were typed in by hand at first. Later, at the owner's request, Lekha fills in Google Play's price in India, labelled as such, for the owner to check: for the exact ISBN if Google has one (it rarely does for printed books), or else for an edition with the same title and author. Google Books needs the shop's own API key, because its keyless quota is shared worldwide and was used up during testing.

Answers are cached for a day, errors are shown plainly ("Couldn't reach Open Library…"), and typing a book in always works offline. Adding the new columns to existing databases needed Lekha's first **migration**: numbered SQL files applied once each, tracked by number (now in a one-row table, `lekha_schema`, since Turso refuses SQLite's `PRAGMA user_version`).

**Accounts and roles.** People sign in with a username and password or with Google (Streamlit's built-in OpenID Connect sign-in). An owner invites staff with a one-time code. On every page run, `app.py` reads the person's role fresh from `accounts.db`, shows only the pages that role allows, and points every query at their chosen shop's file. The current shop is held in a `ContextVar`, not a global, because Streamlit serves every visitor from one Python process: a test runs two visits at once and checks neither sees the other's shop. Permissions are also enforced in the services, so a hidden button is never the only protection, and removing someone takes effect on their next click.

**Security** ([full list](security.md)): passwords are stored only as salted **scrypt** hashes, 10 to 128 characters, with very common ones refused; five wrong tries lock an account for 15 minutes, including on the change-password form; a wrong password and an unknown username look identical, in message and in timing; repeated failures from one device are limited; a tab is signed out after 60 idle minutes or when the password changes elsewhere; invite codes are stored as SHA-256 hashes, work once and expire after 7 days. Streamlit reads displayed text as Markdown, so names, titles and reasons go through an escaping helper: otherwise a book title like *The $100 Startup* would turn into maths, and a display name could load a picture from another website. Open Library answers are checked (only its own address is fetched, size capped, record IDs validated). By default only the computer running Lekha can open it, because it has no HTTPS. GitHub runs **pip-audit** and **bandit** on every push and weekly. User input reaches SQL only through `?` placeholders. Sorting, which can't use placeholders, picks from a fixed list. A test types `'; DROP TABLE books; --` into search.

## 6. Analytics and SQL

Every analytics query (`sql/analytics/`) starts from one shared definition, so no chart can count cancelled sales by accident:

```sql
WITH period_lines AS (
    SELECT s.sale_id, s.sale_datetime, si.book_id, b.genre, si.quantity,
           si.quantity * si.unit_price_paise AS revenue_paise
    FROM sales s
    JOIN sale_items si ON si.sale_id = s.sale_id
    JOIN books b       ON b.book_id = si.book_id
    WHERE s.status = 'completed'
      AND s.sale_datetime >= :start AND s.sale_datetime < :end   -- half-open range
      AND (:genre IS NULL OR b.genre = :genre)
)
SELECT book_id, SUM(quantity) AS copies,
       RANK() OVER (ORDER BY SUM(quantity) DESC) AS copies_rank   -- ties share a rank
FROM period_lines
GROUP BY book_id
```

| Work | Where | Why |
|---|---|---|
| Filter, join, sum, group, rank | SQL | Next to the data |
| Fill empty weeks with zero | pandas `reindex` | One line in pandas, awkward in SQL |
| Periods, percentages, wording | Python | Easy to test |

**Method: define, calculate by hand, then code.** Every metric was written out and worked by hand on the small sample dataset first (`docs/analytics.md`). The tests assert those numbers.

## 7. Results on the test dataset

The **fictional test dataset** (12 books, 15 sales, 1 cancelled) exists only inside the tests. Every figure was worked out by hand first:

| Figure | Hand calculation | App |
|---|---|---|
| Revenue | ₹11,144.00 | ₹11,144.00 |
| Transactions / copies | 14 / 29 | 14 / 29 |
| Average sale | 1,114,400 ÷ 14 = ₹796.00 | ₹796.00 |
| Top genre | Fiction ₹4,040.00 (36.3%) | same |
| Estimated gross profit | ₹3,992.00 on ₹10,247.00 covered (92.0%), margin 39.0% | same |

The app showed exactly those figures, and a page test still checks them.

An earlier version used a larger *generated* dataset for screenshots. It was removed: screenshots now show the real, empty shop and live Open Library results, so nothing in the project's pictures is invented.

**Observations** are written to match: *"Fiction brought in the most revenue: ₹4,040 of ₹11,144 (36.3%) across 14 sales."* Beside it: *"Worth trying: consider a Fiction display or table."* With so few sales, the page says once, above the findings, that they are hints, not patterns. Each finding's limit is kept in the code, and shown when there is nothing to try.

## 8. Interface and design decisions

- **A redesign, reviewed and rebuilt page by page.** A design review scored the first, decorative version 25/40 (no first-run states, a slow till, a generic metric-card template). The redesign was drawn on a canvas, reviewed again (33/40), signed off, then built one page per pull request, each test-first and checked in a browser against its artboard.
- **Identity:** a calm, light dashboard. The logo is लेखा hanging from a crimson bar (the line Devanagari letters hang from), with one highlight colour, Manuscript Crimson, on warm off-white; Newsreader headings, Inter text, 6px corners, Indian number formats (₹1,25,000). Status is a word and an icon in ink, never a colour. The decorative hero, ornaments and uppercase labels of the first version are gone.
- **Less text:** in review the owner asked for pages that read at a glance, so lines under titles and headings were cut across every page; a line stays only when it says something the screen doesn't.
- **One job per page:** Overview is today and what to do, Insights is trends, Sales is the till. Each role sees only the pages it can use; Team, Settings, switching shops and Sign out sit in an account menu.
- **Honest charts:** one series, one hue; the period still running is a dashed outline marked "so far"; the latest finished bar is the one in full colour; every chart can be read as a table.
- **Phones:** cards stack, book tables become lists, and a hidden desktop or phone version takes no space.
- **Accessibility:** each page has its own tab title, one h1, a visible 2px focus outline on every control, status in words, and text measured at 4.5:1 or more on every page.
- **Tokens:** colours and a six-step spacing scale live in `.streamlit/config.toml` and `ui/styles.css`, ready to map onto Figma variables.

## 9. Testing

| Kind | What it proves | Count |
|---|---|---|
| Schema rules | Bad data is refused by the database itself | 34 |
| Test dataset | Queries match hand calculations | 10 |
| Services | Books, money, inventory, sales, analytics behave as defined, including rollbacks; the catalogue can be searched by ISBN; the Insights chart groups by day, week or month and shows whole weeks; findings say whether they're good news or worth a look; one reorder level for every book | 151 |
| Open Library and migration | Lookups and searches against **real saved Open Library responses** (no internet needed); genre suggestions; plain errors; a Phase 7 database upgraded without losing data ; the schema version kept in a table, and an older file's version carried over | 34 |
| Google Books | Prices from the exact ISBN, or else by title and author against **real saved Google answers**: same title or a longer edition title, same author, English before translations; other currencies, free and not-for-sale books ignored; only Google Books' address fetched; the key never shown in errors; a key read from secrets only when it looks like one; tests never read the real secrets file or reach the internet | 44 |
| Accounts and shops | Password hashing, rules and lockout, Google accounts, invite codes, every role's limits, a shop never losing its last owner, two shops never seeing each other's books, two simultaneous visitors kept apart, who-did-what recorded ; a new shop undone when its database can't be set up ; nobody owns two shops with the same name | 50 |
| Security | Escaping of names and titles, limits on repeated attempts, password changes and lockout, Open Library answers checked, input sizes, safe server settings ; the theme keeps one highlight colour and no pure white, and status messages stay ink | 28 |
| Redesign foundations | Fair comparisons ("12% more than ₹43,080", and none when there's nothing to compare against); a summary sentence for every case, including a brand-new shop; today so far against the same time last week, to the minute; whole-rupee amounts with Indian grouping; the new page pieces escape text and never show a missing figure as a real one; the sign-in wordmark and card headings; Overview's reorder list, latest sales (with their books) and this week's best sellers, and the tables and cover shelf that show them; the till's search (exact ISBN, title, author) and basket rules (never more copies than the shelf); stock in words (Out of stock, Low, In stock) and the line under the catalogue; the low-stock note and the line that says what a stock correction will record; headers, card headings and steps that work without their extra line; the line under estimated gross profit, for every share of costed books; Insights' date span, the sentence above its chart, the small-sample note, genre bars, finding cards and the progress bar ; the sign-in logo (the bar, लेखा hidden from screen readers, the name as the heading) and one icon per status kind ; every chart bar in one shade of crimson ; the logo's bar and word in one stroke, nothing cut off | 146 |
| Pages (`AppTest`) | Every page opens; sign up, create a shop and land on it; staff see no editing, stock correction, profit or Team page; removed staff lose access on their next click; an empty shop shows real zeros; a real book added by ISBN saves exactly what Open Library said plus the owner's price; with a Google Books key, the price filled in and labelled (from the ISBN, or by title when the ISBN has none, and for a book chosen from a title search), and without one, Google never asked; a 2-copy sale reduces stock by exactly 2; a broken database shows a friendly message; a password change signs out other tabs; idle tabs are signed out; repeated failed sign-ins are refused; names show as typed, including in the account menu; Switch shop opens the chosen shop; Sign in and Get started follow the design, with Google as the second way in; Overview for a new shop and a trading one, at a fixed time, with titles shown as typed; a sale at the till from search to Undo, several or no matches, out of stock, staff sales and cancelling; Books searched by ISBN, and both "Add a book" buttons opening the right tab; Inventory with nothing to reorder, and a correction that matches the count recording nothing; Insights' figures against hand calculations, comparisons with the period before, the chart's grouping, the top five best sellers, the genre filter, a shop with under two weeks of sales and a period with none; Team's members, role changes (removing asks first) and an invite code shown once; Settings for owners, staff and a password change ; a shop whose database can't be set up isn't created ; a second shop with the same name refused on the page | 62 |
| Hosting on Turso | `turso.py`, Lekha's own connection to Turso's HTTP API, behaving like `sqlite3`: rows by column name, named parameters, looping over rows, `IntegrityError` for broken rules and wrong types, transactions that commit or roll back; Lekha's files mapped to Turso databases, an address that must be encrypted, a token that must be set; tables checked once per run on Turso; settings read from the app's secrets; the token never shown. **Every other test runs a second time through the same driver** ; one request per query, BEGIN sent with the first statement, one secure connection kept and reused, a stale connection retried only for reads, a refused request never showing the token; against a stand-in Turso that copies the real one's answers ; the keep-awake job runs well inside the 12-hour sleep, can only read the repository and needs no secrets | 57 |
| Review, January 2027 | Indian time wherever Lekha runs; a double click saves once (also while the first click is still saving); either form of an ISBN finds the book; older sales can be reached and cancelled; far-too-large numbers refused; two owners stepping down together still leave one; `query.py` reads a shop without being able to change it; the one reviewed exception in the vulnerability check | 39 |
| Requests to Turso | Each page asks the database no more often than it needs to; foreign keys still enforced | 8 |
| **Total** | Run on every push and pull request by GitHub Actions (twice: through `sqlite3` and through Turso's driver) | **663** |

**Testing the tests.** Twice I broke the code on purpose to check a test could fail: once removing the foreign-key PRAGMA (a bad sale line got in), once removing the sale rollback (stock was left at 6 instead of 8). Both times the relevant test caught it.

**Accessibility audit.** A script measured the contrast of every piece of text against its real background on all five pages. **37 failures** (chart axis text at 3.15:1) became **0**, and placeholder hints, measured separately, went from 3.89:1 to 6.61:1 (target 4.5:1).

**Mistakes the process caught**, all recorded in `docs/testing-log.md`: a form that didn't empty after saving (it would have allowed duplicate books), wrong expectations in my own tests (an alphabetical order, a float example), chart labels cut off on phones, and a claim in my own design notes about a "partial week" that turned out to be wrong.

## 10. Limitations and next steps

**Limitations**
- Runs on one computer or server, not hosted online yet, and without HTTPS of its own (so only that computer can open it by default).
- A password sign-in lasts until the tab is refreshed; there's no "forgot password" yet.
- Google sign-in hasn't yet been tried with real Google credentials.
- No delivery or supplier records, so profit uses each book's current cost and stock can't be rebuilt from history.
- No partial returns or discounts.
- Patterns only appear once real sales have been recorded; the tested dataset is far too small for patterns.
- Book details are only as good as Open Library's records, and looking books up needs the internet.
- The 30-sale "hint, not a pattern" threshold is a judgement call, not a statistical test.

**Next steps**
- A fuller visual redesign from Figma, using the existing tokens.
- Deliveries with cost per delivery, for accurate profit and a full stock history.
- Comparison with the previous period; CSV import and export.
- An online demo (with the caveat that free hosting resets its storage).

---

*Source: [github.com/priyal-baraya/lekha](https://github.com/priyal-baraya/lekha). Detailed reasoning: [decision log](decision-log.md) · [testing log](testing-log.md) · [analytics definitions](analytics.md).*
