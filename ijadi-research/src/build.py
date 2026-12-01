"""Build the content bank: Markdown report + JSON data for the HTML page."""
import json, os, re
import sources, report as R

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.dirname(HERE)
S = sources.SOURCES
CATS = {1:"Daily problems",2:"Myths",3:"Mistakes to avoid",4:"Terms & glossary",5:"AI prompts",6:"Guides & playbooks",
 7:"Scripts & objections",8:"Lead gen & marketing",9:"Compliance & regulation",10:"Market & carrier updates",11:"Tech stack & AI",
 12:"Productivity",13:"Career & business growth",14:"Seasonal hooks",15:"Retention & client experience",16:"Data & stats",
 17:"Contrarian / hot takes",18:"Templates & tools",19:"Humor & relatable",20:"Case studies & stories",
 21:"AI search visibility (new)",22:"Captive-channel shake-up (new)"}
VER = {"R":"Reddit, observed","Rs":"Reddit, date est.","P":"publisher URL, not opened","S":"secondary","O":"older / pre-2025"}

ideas = []
for line in open(os.path.join(HERE, "ideas.txt"), encoding="utf-8"):
    if not line.strip() or line.startswith("#"): continue
    f = [x.strip() for x in line.split(" | ")]
    assert len(f) == 14, line
    ideas.append(dict(n=len(ideas)+1, title=f[0], cat=int(f[1]), catName=CATS[int(f[1])], seg=f[2], lob=f[3], pain=f[4],
        ev=f[5].split(), score=int(f[6]), timing="Evergreen" if f[7]=="E" else "Timely", fmt=f[8], platform=f[9],
        hook=f[10], cta=f[11], ijadi=f[12], comp=f[13]))
for i in ideas:
    for k in i["ev"]: assert k in S, (i["n"], k)

def cite(k, md=True):
    lab, date, url, v = S[k]
    return f"[{lab}]({url}) ({date}; {VER[v]})" if md else {"k":k,"label":lab,"date":date,"url":url,"ver":v}

def cites(keys): return "; ".join(cite(k) for k in keys.split())
esc = lambda s: s.replace("|", "/")

md = [f"# {R.TITLE}", f"Prepared for Ijadi (ijadi.io). Research as of {R.AS_OF}. Planning window: {R.WINDOW}.", "",
      "> Every figure links to its source with a verification label. Items flagged Y under Compliance need legal review before publishing. This is research, not legal advice.", "",
      "## How this was researched", *[f"- {m}" for m in R.METHOD], "",
      "## Part 1: Research summary", "### Pain & Desire Map: top 25 agent problems",
      "| # | Problem | Frequency | Intensity | Who feels it | Evidence |", "|---|---|---|---|---|---|"]
for p in R.PAINS: md.append(f"| {p[0]} | {p[1]} | {p[2]} | {p[3]} | {p[5]} | {cites(p[4])} |")
md += ["", "### Top 15 desired outcomes", "| # | Desired outcome | Frequency | Evidence |", "|---|---|---|---|"]
for d in R.DESIRES: md.append(f"| {d[0]} | {d[1]} | {d[2]} | {cites(d[3])} |")
md += ["", "### Top 10 trending topics right now"]
for i, t in enumerate(R.TRENDS, 1): md.append(f"{i}. **{t[0]}.** {t[1]} Sources: {cites(t[2])}")
md += ["", "### Format & platform insights"]
for p in R.PLATFORMS: md.append(f"- **{p[0]}:** {p[1]} ({cites(p[2])})")

md += ["", f"## Part 2: Content idea bank ({len(ideas)} ideas)",
       f"Ijadi tie-ins: {sum(1 for i in ideas if i['ijadi'].lower()!='none')} of {len(ideas)} ideas ({round(100*sum(1 for i in ideas if i['ijadi'].lower()!='none')/len(ideas))}%). Compliance-flagged: {sum(1 for i in ideas if i['comp'].startswith('Y'))}.", ""]
hdr = "| # | Title / Hook | Category | Target agent segment | Line of business | Pain or desire | Evidence | Demand | Evergreen / Timely | Best format | Best platform | Opening hook line | CTA | Ijadi tie-in | Compliance flag |"
md += [hdr, "|" + "---|"*15]
for i in ideas:
    ev = "; ".join(f"[{S[k][0][:70]}]({S[k][2]}) ({S[k][1]})" for k in i["ev"])
    md.append("| " + " | ".join(esc(str(x)) for x in [i["n"], i["title"], i["catName"], i["seg"], i["lob"], i["pain"]]) + f" | {ev} | " +
              " | ".join(esc(str(x)) for x in [i["score"], i["timing"], i["fmt"], i["platform"], i["hook"], i["cta"], i["ijadi"], i["comp"]]) + " |")

byn = {i["n"]: i for i in ideas}
md += ["", "## Part 3: Priority picks", "### Top 20 to produce first (demand x ease x brand fit)", "| Rank | # | Idea | Demand | Why now | Key source |", "|---|---|---|---|---|---|"]
for r, (n, why) in enumerate(R.TOP20, 1):
    i = byn[n]; md.append(f"| {r} | {n} | {esc(i['title'])} | {i['score']} | {why} | {cite(i['ev'][0])} |")
md += ["", "### 5 lead magnets (gated downloads)"]
for m in R.MAGNETS: md.append(f"- **{m[0]}:** {m[1]} Sources: {cites(m[2])}")
md += ["", "### 5 recurring series"]
for s in R.SERIES: md.append(f"- **{s[0]}** ({s[2]}): {s[1]}")
md += ["", "## Part 4: 30-day content calendar (Dec 2 - Dec 31, 2026)", "Numbers refer to the idea bank. Key dates: AEP ends Dec 7; HealthCare.gov open enrollment ends Dec 15; MA OEP opens Jan 1; FCC 26-67 in effect since Nov 25.", "",
       "| Date | Theme | LinkedIn | Facebook | Instagram | YouTube | Blog |", "|---|---|---|---|---|---|---|"]
for c in R.CALENDAR: md.append("| " + " | ".join(c) + " |")
md += ["", "## Final step", "### (a) 3 gaps competitors aren't covering that Ijadi could own"]
for i, g in enumerate(R.GAPS, 1): md.append(f"{i}. **{g[0]}.** {g[1]} Sources: {cites(g[2])}")
md += ["", "### (b) The 3 assumptions we're least confident about"]
for i, a in enumerate(R.ASSUMPTIONS, 1): md.append(f"{i}. **{a[0]}.** {a[1]}")
used = sorted({k for i in ideas for k in i["ev"]} | {k for p in R.PAINS for k in p[4].split()} | {k for t in R.TRENDS for k in t[2].split()})
md += ["", "## Source list", "| Key | Source | Date | Verification |", "|---|---|---|---|"]
for k in sorted(S): md.append(f"| {k} | [{esc(S[k][0])}]({S[k][2]}) | {S[k][1]} | {VER[S[k][3]]} |")
open(os.path.join(OUT, "agent-content-bank-2027.md"), "w", encoding="utf-8").write("\n".join(md) + "\n")

data = dict(asOf=R.AS_OF, window=R.WINDOW, method=R.METHOD, cats=CATS, ver=VER,
    sources={k: dict(label=v[0], date=v[1], url=v[2], ver=v[3]) for k, v in S.items()},
    ideas=ideas,
    pains=[dict(id=p[0], problem=p[1], freq=p[2], intensity=p[3], ev=p[4].split(), who=p[5]) for p in R.PAINS],
    desires=[dict(id=d[0], outcome=d[1], freq=d[2], ev=d[3].split()) for d in R.DESIRES],
    trends=[dict(title=t[0], text=t[1], ev=t[2].split()) for t in R.TRENDS],
    platforms=[dict(name=p[0], text=p[1], ev=p[2].split()) for p in R.PLATFORMS],
    top20=[dict(n=n, why=w) for n, w in R.TOP20],
    magnets=[dict(name=m[0], text=m[1], ev=m[2].split()) for m in R.MAGNETS],
    series=[dict(name=s[0], text=s[1], where=s[2]) for s in R.SERIES],
    calendar=[list(c) for c in R.CALENDAR],
    gaps=[dict(title=g[0], text=g[1], ev=g[2].split()) for g in R.GAPS],
    assumptions=[dict(title=a[0], text=a[1]) for a in R.ASSUMPTIONS])
for blk in ("pains","desires","trends","platforms","magnets","gaps"):
    for x in data[blk]:
        for k in x["ev"]: assert k in S, (blk, k)
json.dump(data, open(os.path.join(OUT, "site", "bank.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
print(len(ideas), "ideas;", len(md), "md lines")
