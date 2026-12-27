"""Vector charts and paginated practice evidence. Receives no raw speech."""

import math
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "report-deps", ROOT / "build/report-deps"):
    library = folder / sys.implementation.cache_tag
    if library.is_dir():
        sys.path.insert(0, str(library))
        break

try:
    import reportlab
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen.canvas import Canvas
except ImportError as error:
    raise ValueError(
        "PDF support is missing. Run scripts/report-deps.sh in the checkout"
    ) from error

WIDTH, HEIGHT = A4
LEFT, RIGHT = 37, WIDTH - 37
NAVY, INK, MUTED = "#102944", "#152F48", "#496279"
TEAL, MINT, BLUE = "#00736B", "#69E1C2", "#386BB8"
GRAY, LIGHT, PALE, WHITE = "#D8E2E8", "#F3F7F9", "#E4F5EF", "#FFFFFF"
LABELS = {
    "wording": "Wording",
    "difficulty": "Difficulty",
    "follow_up": "Follow-up",
    "scrap": "Scrap",
}
REASONS = {
    "missing_reference": "No reference",
    "unreviewed_reference": "Unreviewed target",
    "missing_transcript": "No transcript",
    "unreliable_transcript": "Unreliable transcript",
    "free_form": "Free-form",
    "discarded": "Discarded",
}


def fonts():
    if "Desk" in pdfmetrics.getRegisteredFontNames():
        return
    for folder, plain, bold in [
        ("/System/Library/Fonts/Supplemental", "Arial Unicode.ttf", "Arial Bold.ttf"),
        ("/System/Library/Fonts/Supplemental", "Arial.ttf", "Arial Bold.ttf"),
        ("/usr/share/fonts/truetype/dejavu", "DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
        (Path(reportlab.__file__).parent / "fonts", "Vera.ttf", "VeraBd.ttf"),
    ]:
        if (Path(folder) / plain).is_file() and (Path(folder) / bold).is_file():
            pdfmetrics.registerFont(TTFont("Desk", str(Path(folder) / plain)))
            pdfmetrics.registerFont(TTFont("DeskBold", str(Path(folder) / bold)))
            return


def count(n, noun):
    return f"{n} {noun}" + ("" if n == 1 else "s")


def duration(seconds):
    minutes, seconds = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{seconds:02}"


def percent(ratio):
    return "N/A" if ratio is None else f"{ratio:.1%}"


def words(row):
    return f"{row['correct']:,} / {row['ref_words']:,}" if row["ref_words"] else "N/A"


def lines(value, width, size, font="Desk"):
    """Wrap prose and long IDs, keeping evidence inside its column."""
    result = []
    for paragraph in str(value).split("\n"):
        current = ""
        for token in paragraph.split():
            candidate = (current + " " + token).strip()
            if pdfmetrics.stringWidth(candidate, font, size) <= width:
                current = candidate
                continue
            if current:
                result.append(current)
            current = ""
            for char in token:
                if pdfmetrics.stringWidth(current + char, font, size) > width:
                    result.append(current)
                    current = ""
                current += char
        result.append(current)
    return result


class Report:
    def __init__(self, path, data, metadata):
        fonts()
        self.pdf = Canvas(str(path), pagesize=A4, pageCompression=1)
        self.pdf.setTitle("Daily practice | " + data["day"])
        self.pdf.setAuthor("Roleplay Desk")
        self.pdf.setCreator("Roleplay Desk")
        self.pdf.setSubject("Practice history and retained scripted responses")
        self.data, self.meta = data, metadata
        self.zone = ZoneInfo(data["timezone"])
        self.day = date.fromisoformat(data["day"])
        self.y = 0

    def text(
        self, x, y, value, size=10, color=INK, bold=False, align="left", limit=None
    ):
        font = "DeskBold" if bold else "Desk"
        value = str(value)
        pdf = self.pdf
        if limit:
            width = pdfmetrics.stringWidth(value, font, size)
            if width > limit:
                size *= limit / width
        pdf.setFillColor(HexColor(color))
        pdf.setFont(font, size)
        {
            "left": pdf.drawString,
            "right": pdf.drawRightString,
            "center": pdf.drawCentredString,
        }[align](x, HEIGHT - y, value)

    def rect(self, x, y, w, h, color):
        self.pdf.setFillColor(HexColor(color))
        self.pdf.rect(x, HEIGHT - y - h, w, h, stroke=0, fill=1)

    def rule(self, x, y, right, color=GRAY):
        self.rect(x, y, right - x, 0.65, color)

    def header(self, cover=False):
        self.rect(0, 0, WIDTH, 113 if cover else 84, NAVY)
        for index, height in enumerate((7, 15, 10, 19, 7)):
            self.rect(LEFT + index * 4, 29 - height / 2, 2.1, height, MINT)
        self.text(LEFT + 29, 33, "ROLEPLAY DESK", 10, MINT, True)
        self.text(
            RIGHT, 33, "PRACTICE   /   " + self.day.isoformat(), 9, WHITE, True, "right"
        )
        if cover:
            self.text(LEFT, 72, "Daily practice report", 27, WHITE, True)
            self.text(
                LEFT,
                94,
                self.day.strftime("%A, %d %B %Y") + "   /   " + self.data["timezone"],
                10,
                WHITE,
            )
            self.text(
                RIGHT,
                93,
                f"Revision {self.meta['report_revision']:02}",
                10,
                MINT,
                True,
                "right",
            )
        else:
            self.text(LEFT, 65, "Session and question review", 20, WHITE, True)
        self.rule(LEFT, HEIGHT - 46, RIGHT)
        self.text(
            LEFT,
            HEIGHT - 28,
            f"Local practice   /   Revision {self.meta['report_revision']:02}   /   Metrics v{self.meta['metrics_version']}   /   Input {self.meta['input_cutoff']}",
            8.5,
            MUTED,
        )
        self.text(
            RIGHT,
            HEIGHT - 28,
            f"{self.data['day']}     /     {self.pdf.getPageNumber():02}",
            8.5,
            MUTED,
            True,
            "right",
        )
        self.y = 108

    def chart(self, x, active):
        days = self.data["days"]
        width = (RIGHT - LEFT - 26) / 2
        label = "Practice time" if active else "Reference-word accuracy"
        self.text(x, 242, label, 13, INK, True)
        if active:
            for pos, color, legend in ((x, BLUE, "Active"), (x + 62, TEAL, "Speaking")):
                self.rect(pos, 254, 7, 7, color)
                self.text(pos + 12, 261, legend, 9, MUTED)
            self.text(x + width, 261, "minutes", 9, MUTED, align="right")
        else:
            self.text(x, 261, "Gaps mark days without scorable attempts.", 9, MUTED)
        values = [d["active_seconds"] / 60 if active else d["accuracy"] for d in days]
        top = max(1, max(values)) if active else 1
        if active:
            step = 10 ** max(0, len(str(int(top))) - 1)
            top = step * math.ceil(top / step)
        left = x + 31
        base, height = 374, 82
        gap = (width - 31) / 7
        for part in (0, 0.5, 1):
            y = base - height * part
            self.rule(left, y, x + width)
            self.text(
                left - 5,
                y + 3,
                f"{part * top:g}" if active else f"{part:.0%}",
                8,
                MUTED,
                align="right",
                limit=25,
            )
        prior = None
        for index, (row, value) in enumerate(zip(days, values)):
            midpoint = left + (index + 0.5) * gap
            self.text(
                midpoint,
                391,
                row["day"][-2:],
                9,
                TEAL if index == 6 else MUTED,
                index == 6,
                "center",
            )
            if not active:
                self.text(
                    midpoint,
                    281,
                    percent(value),
                    8,
                    TEAL if value is not None else MUTED,
                    True,
                    "center",
                    gap - 1,
                )
            if value is None:
                prior = None
                continue
            y = base - height * value / top
            if active:
                self.rect(midpoint - 9, y, 8, base - y, BLUE)
                h = height * row["speaking_seconds"] / 60 / top
                self.rect(midpoint + 1, base - h, 8, h, TEAL)
                label = (
                    "<0.1" if 0 < value < 0.05 else f"{value:.1f}".removesuffix(".0")
                )
                self.text(midpoint, y - 5, label, 8, INK, True, "center", gap - 1)
            else:
                if prior:
                    self.pdf.setStrokeColor(HexColor(TEAL))
                    self.pdf.setLineWidth(1.75)
                    self.pdf.line(prior[0], HEIGHT - prior[1], midpoint, HEIGHT - y)
                prior = (midpoint, y)
                self.pdf.setFillColor(HexColor(TEAL))
                self.pdf.circle(midpoint, HEIGHT - y, 3.2, stroke=0, fill=1)

    def cover(self):
        self.header(cover=True)
        days, week = self.data["days"], self.data["week"]
        today, previous = days[-1], days[-2]
        stats = [
            ("ELAPSED", duration(today["elapsed_seconds"])),
            ("ACTIVE PRACTICE", duration(today["active_seconds"])),
            ("SPEAKING", duration(today["speaking_seconds"])),
            ("CORRECT WORDS", words(today)),
        ]
        for index, (label, value) in enumerate(stats):
            x = LEFT + index * (RIGHT - LEFT + 10) / 4
            self.text(x, 141, label, 9, MUTED, True)
            self.text(
                x, 169, value, 23, TEAL if index in (1, 3) else INK, True, limit=119
            )
        self.text(
            LEFT,
            190,
            "    /    ".join(
                (
                    count(today["sessions"], "session"),
                    count(today["retained_questions"], "retained question"),
                    count(today["discarded_questions"], "discarded question"),
                )
            )
            if today["sessions"]
            else "No reviewed practice sessions for this date.",
            10,
            MUTED,
            limit=RIGHT - LEFT,
        )
        self.rule(LEFT, 205, RIGHT)
        self.text(
            RIGHT,
            221,
            f"{days[0]['day']}   to   {today['day']}",
            8.5,
            MUTED,
            align="right",
        )
        self.chart(LEFT, True)
        self.chart((RIGHT + LEFT + 26) / 2, False)
        self.text(LEFT, 429, "Daily and seven-day results", 15, INK, True)
        xvalues = (LEFT + 8, 187, 257, 337, 411, 480, RIGHT - 8)
        for n, (label, row) in enumerate(
            [
                ("Period", None),
                ("Selected day", today),
                ("Previous day", previous),
                ("7 days", week),
            ]
        ):
            y = 442 + n * 27
            self.rect(LEFT, y, RIGHT - LEFT, 26, [NAVY, PALE, WHITE, LIGHT][n])
            values = (
                (
                    label,
                    duration(row["active_seconds"]),
                    duration(row["speaking_seconds"]),
                    words(row),
                    percent(row["accuracy"]),
                    percent(row["wer"]),
                    row["excluded"],
                )
                if row
                else (
                    label,
                    "Active",
                    "Speaking",
                    "Correct / N",
                    "Accuracy",
                    "WER",
                    "Excluded",
                )
            )
            for col, (x, value) in enumerate(zip(xvalues, values)):
                self.text(
                    x,
                    y + 17,
                    value,
                    9 if n == 0 else 10,
                    WHITE if n == 0 else INK,
                    n in (0, 1),
                    "right" if col else "left",
                    limit=(x - xvalues[col - 1] - 6 if col else 87),
                )
        self.text(
            LEFT,
            568,
            "Seven-day rates use all eligible reference words as the denominator. Times are hours:minutes:seconds.",
            9,
            MUTED,
            limit=RIGHT - LEFT,
        )
        self.text(LEFT, 604, "Requested question changes", 15, INK, True)
        self.text(
            RIGHT,
            603,
            count(sum(today["changes"].values()), "request"),
            10,
            TEAL,
            True,
            "right",
        )
        for i, (kind, label) in enumerate(LABELS.items()):
            x = LEFT + i * (RIGHT - LEFT + 10) / 4
            self.rect(x, 616, 121, 33, LIGHT)
            self.text(x + 8, 637, label, 10, INK)
            self.text(x + 112, 637, today["changes"][kind], 12, TEAL, True, "right")
        self.text(LEFT, 684, "Scoring coverage", 15, INK, True)
        self.text(
            LEFT,
            707,
            f"{today['scored']} of {count(today['retained_attempts'], 'retained attempt')} scored    /    {today['excluded']} excluded in total, including {today['discarded_attempts']} discarded"
            if today["retained_attempts"] + today["discarded_attempts"]
            else "No attempts recorded.",
            10,
            INK,
            limit=RIGHT - LEFT,
        )
        self.text(
            LEFT,
            726,
            "    /    ".join(
                count(today[name + "s"], name)
                for name in ("substitution", "deletion", "insertion")
            )
            if today["scored"]
            else "No scorable reference words for this day.",
            10,
            INK,
            limit=RIGHT - LEFT,
        )
        self.rule(LEFT, 743, RIGHT)
        self.text(
            LEFT,
            762,
            "N counts reference words. Correct = N - substitutions - deletions. Word error rate (WER) also counts insertions.",
            9,
            MUTED,
            limit=RIGHT - LEFT,
        )
        self.text(
            LEFT,
            777,
            "These measures describe transcript agreement. They cannot assess pronunciation or technical quality.",
            9,
            MUTED,
            limit=RIGHT - LEFT,
        )

    def next_page(self):
        self.pdf.showPage()
        self.header()

    def table(self, title, headings, widths, rows, empty, *, with_guide=False):
        """Keep rows together and repeat the heading when the section continues."""
        # A combined day needs space for session IDs and review decisions.
        # Reduce whitespace only, retaining the same type and line spacing.
        compact = len(self.data["evidence"]["sessions"]) > 1
        padding, gap = (8, 18) if compact else (12, 20)
        guide = 89 if with_guide else 0

        def heading(continued=False):
            self.text(
                LEFT,
                self.y + 9,
                title + (" (continued)" if continued else ""),
                14,
                INK,
                True,
            )
            self.y += 20
            if rows:
                self.rect(LEFT, self.y, RIGHT - LEFT, 23, NAVY)
                x = LEFT + 6
                for width, label in zip(widths, headings):
                    self.text(x, self.y + 15, label, 9, WHITE, True, limit=width - 10)
                    x += width
                self.y += 23

        if not rows:
            if self.y + guide > HEIGHT - 112:
                self.next_page()
            heading()
            self.text(LEFT, self.y + 10, empty, 10, MUTED)
            self.y += 39
            return
        for i, values in enumerate(rows):
            cells = [lines(v, w - 11, 9) for v, w in zip(values, widths)]
            height = padding + 12 * max(map(len, cells))
            # Keep the last request and the reading guide on the same page.
            bottom = HEIGHT - 59
            if guide and i == len(rows) - 1:
                bottom = HEIGHT - 52 - gap - guide
            if self.y + height + (43 if i == 0 else 0) > bottom:
                self.next_page()
                heading(i != 0)
            elif i == 0:
                heading()
            self.rect(
                LEFT, self.y, RIGHT - LEFT, height, LIGHT if i % 2 == 0 else WHITE
            )
            x = LEFT + 6
            for width, cell in zip(widths, cells):
                for j, line in enumerate(cell):
                    self.text(x, self.y + padding / 2 + 9 + 12 * j, line, 9, INK)
                x += width
            self.y += height
        self.rule(LEFT, self.y, RIGHT)
        self.y += gap

    def details(self):
        self.next_page()
        evidence = self.data["evidence"]
        indices = {
            s["input_id"]: index for index, s in enumerate(evidence["sessions"], 1)
        }

        def local_time(stamp):
            local = datetime.fromisoformat(stamp).astimezone(self.zone)
            return local.strftime(
                "%H:%M:%S" if local.date() == self.day else "%d %b\n%H:%M:%S"
            )

        def question(row):
            return f"{indices[row['input_id']]} / {row['question_id']}"

        self.table(
            "Practice sessions",
            ("#", "Session / scenario", "Start", "Elapsed", "Active", "Speaking"),
            (27, 205, 75, 71, 71, 72),
            [
                (
                    indices[s["input_id"]],
                    f"{s['session_id']}   /   r{s['revision']}\n{s['scenario_id']}",
                    local_time(s["started_at"]),
                    duration(s["elapsed_seconds"]),
                    duration(s["active_seconds"]),
                    duration(s["speaking_seconds"]),
                )
                for s in evidence["sessions"]
            ],
            "No reviewed practice sessions on this date.",
        )
        decisions = {"keep": "Kept", "revise": "Revised", "scrap": "Discarded"}
        requests = {
            (row["input_id"], row["question_id"]): row["request_from"]
            for row in evidence["questions"]
            if "request_from" in row
        }
        attempts = []
        present = set()
        for a in evidence["attempts"]:
            key = a["input_id"], a["question_id"]
            present.add(key)
            result = words(a)
            if not a["scorable"]:
                result = REASONS[a["exclusion"]]
                if a["rubric_result"]:
                    result += "\nRubric rating " + a["rubric_result"]
                    if a.get("rubric_version") == "design-v1":
                        result += "\n" + a["rubric_version"]
            attempts.append(
                (
                    question(a) + "\n" + a["attempt_id"] + " / " + a["revision_id"],
                    "Requested" if key in requests else decisions[a["decision"]],
                    result,
                    f"{a['substitutions']} / {a['deletions']} / {a['insertions']}"
                    if a["scorable"]
                    else "-",
                    percent(a["accuracy"]),
                    percent(a["wer"]),
                )
            )
        for row in evidence["questions"]:
            if (row["input_id"], row["question_id"]) not in present:
                attempts.append(
                    (
                        question(row)
                        + "\n"
                        + row.get("request_from", row["final_revision"]),
                        "Requested"
                        if "request_from" in row
                        else decisions[row["disposition"]],
                        "No attempt",
                        "-",
                        "N/A",
                        "N/A",
                    )
                )
        self.table(
            "Questions and attempts",
            ("# / Question", "Decision", "Correct / N", "S / D / I", "Accuracy", "WER"),
            (145, 68, 107, 76, 67, 58),
            attempts,
            "No attempts were recorded.",
        )

        def revision(change):
            old = change["old_revision"]
            review = change.get("review")
            if review:
                ids = "#" + str(review["suggestion"])
                if review["owner"] != review["suggestion"]:
                    ids += " via #" + str(review["owner"])
                lines = [old + " · " + ids, review["status"].capitalize()]
                if review["status"] == "approved":
                    version = review["result_revision"]
                    lines.append(f"r{version - 1} to r{version}")
                    if review["edited_part"]:
                        lines.append("Follow-up " + str(review["edited_part"]))
                if review["decided_at"]:
                    stamp = datetime.fromisoformat(review["decided_at"] + "+00:00")
                    lines.append(stamp.astimezone(self.zone).strftime("%d %b %Y %H:%M"))
                return "\n".join(lines)
            if (change["input_id"], change["question_id"]) in requests and change[
                "new_revision"
            ] == "requested":
                return old + " (request)"
            return old + " to " + (change["new_revision"] or "discarded")

        changes = [
            (
                local_time(c["requested_at"]),
                question(c),
                LABELS[c["kind"]],
                revision(c),
                c["reason"],
            )
            for c in evidence["changes"]
        ]
        self.table(
            "Requested changes",
            ("Local time", "# / Question", "Request", "Revision", "Reason"),
            (65, 93, 69, 95, 199),
            changes,
            "No changes were requested.",
            with_guide=True,
        )
        self.text(LEFT, self.y + 7, "Reading the evidence", 11, TEAL, True)
        for i, text in enumerate(
            [
                "The session number links each question to a take. The next line identifies the attempt and target revision.",
                "N is the number of reference words. S, D and I count substitutions, deletions and insertions.",
                "WER = (S + D + I) / N. Discarded and unscored attempts contribute no words to either rate.",
                "Active time combines both speakers, counts overlap once and excludes setup, pauses and idle time.",
                "Speaking time counts only the candidate. All times use "
                + self.data["timezone"]
                + ".",
            ]
        ):
            self.text(LEFT, self.y + 24 + 13 * i, text, 9, MUTED, limit=RIGHT - LEFT)

    def write(self):
        self.cover()
        if self.data["evidence"]["sessions"]:
            self.details()
        self.pdf.save()


def render(path, data, metadata):
    Report(path, data, metadata).write()
