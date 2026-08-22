"""Shared stylesheet for the HTML reports."""

CSS = r"""<style>
:root {
  --bg:#FAFAFB; --surface:#FFFFFF; --surface-2:#F3F5F7;
  --ink:#0F1620; --ink-2:#3C4754; --muted:#6B7684;
  --line:#E3E7EC; --line-strong:#CBD2DA;
  --accent:#1A6FA8; --accent-soft:#E8F1F8;
  --good:#1F7A55; --bad:#B23440; --warn:#B4671E;
  --h-vhi:#BFE3CE; --h-hi:#DCEFE1; --h-mid:#F1F3F0; --h-lo:#F7DEDC; --h-vlo:#EFBCBB;
  --heat-ink:#12181f;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg:#0B1016; --surface:#121A23; --surface-2:#18222D;
    --ink:#E7ECF2; --ink-2:#B9C3CE; --muted:#818D9B;
    --line:#212C38; --line-strong:#31404F;
    --accent:#54AEE6; --accent-soft:#12293A;
    --good:#4FC08D; --bad:#E2727C; --warn:#DE9A4C;
    --h-vhi:#1E4D38; --h-hi:#1B3B2E; --h-mid:#222A31; --h-lo:#4A272C; --h-vlo:#6B2F35;
    --heat-ink:#E7ECF2;
  }
}
:root[data-theme="dark"] {
  --bg:#0B1016; --surface:#121A23; --surface-2:#18222D;
  --ink:#E7ECF2; --ink-2:#B9C3CE; --muted:#818D9B;
  --line:#212C38; --line-strong:#31404F;
  --accent:#54AEE6; --accent-soft:#12293A;
  --good:#4FC08D; --bad:#E2727C; --warn:#DE9A4C;
  --h-vhi:#1E4D38; --h-hi:#1B3B2E; --h-mid:#222A31; --h-lo:#4A272C; --h-vlo:#6B2F35;
  --heat-ink:#E7ECF2;
}
* { box-sizing:border-box; }
body {
  margin:0; background:var(--bg); color:var(--ink);
  font-family:"IBM Plex Sans",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
  font-size:16px; line-height:1.65; -webkit-font-smoothing:antialiased;
}
.wrap { max-width:1180px; margin:0 auto; padding:0 28px 96px; }
.col { max-width:70ch; }
h1,h2,h3 { font-family:"IBM Plex Serif",Georgia,serif; text-wrap:balance; }

/* masthead */
header { border-bottom:2px solid var(--ink); padding:56px 0 26px; margin-bottom:38px; }
.kicker { font-family:"IBM Plex Mono",monospace; font-size:11.5px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--accent); margin-bottom:20px; }
h1 { font-size:clamp(38px,6vw,62px); line-height:1.03; margin:0 0 20px; font-weight:600;
  letter-spacing:-.02em; }
.standfirst { font-size:20px; line-height:1.55; color:var(--ink-2); max-width:62ch; margin:0; }
.byline { font-family:"IBM Plex Mono",monospace; font-size:11.5px; color:var(--muted);
  margin-top:28px; display:flex; flex-wrap:wrap; gap:8px 22px; }

/* verdict panel */
.verdict { background:var(--surface); border:1px solid var(--line);
  border-left:3px solid var(--accent); padding:26px 30px; margin:0 0 46px; border-radius:2px; }
.verdict h2 { margin:0 0 14px; font-size:16px; font-family:"IBM Plex Mono",monospace;
  letter-spacing:.1em; text-transform:uppercase; color:var(--accent); font-weight:500; }
.verdict p { margin:0 0 12px; max-width:72ch; }
.verdict p:last-child { margin-bottom:0; }

section { margin:0 0 60px; }
.eyebrow { font-family:"IBM Plex Mono",monospace; font-size:11px; letter-spacing:.16em;
  text-transform:uppercase; color:var(--muted); display:block; margin-bottom:10px; }
h2.sec { font-size:30px; margin:0 0 18px; font-weight:600; letter-spacing:-.01em; }
h3 { font-size:19px; margin:34px 0 10px; font-weight:600; }
p { margin:0 0 16px; }
strong { font-weight:600; }
em { font-style:italic; }
a { color:var(--accent); }

/* stat strip */
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(168px,1fr)); gap:1px;
  background:var(--line); border:1px solid var(--line); margin:26px 0 8px; }
.stat { background:var(--surface); padding:18px 20px; }
.stat .v { font-family:"IBM Plex Mono",monospace; font-size:27px; font-weight:500;
  letter-spacing:-.02em; font-variant-numeric:tabular-nums; line-height:1.15; }
.stat .l { font-size:12px; color:var(--muted); margin-top:6px; line-height:1.4; }
.stat.neg .v { color:var(--bad); } .stat.pos .v { color:var(--good); }

/* tables */
.scroll { overflow-x:auto; margin:22px 0 10px; border:1px solid var(--line);
  background:var(--surface); }
table { border-collapse:collapse; width:100%; font-size:13.5px; min-width:640px; }
th { font-family:"IBM Plex Mono",monospace; font-size:10.5px; letter-spacing:.09em;
  text-transform:uppercase; color:var(--muted); font-weight:500; text-align:left;
  padding:12px 13px; border-bottom:1px solid var(--line-strong); white-space:nowrap;
  background:var(--surface-2); }
td { padding:10px 13px; border-bottom:1px solid var(--line); vertical-align:top; }
tbody tr:last-child td { border-bottom:none; }
.num { font-family:"IBM Plex Mono",monospace; font-variant-numeric:tabular-nums;
  text-align:right; white-space:nowrap; }
th.num { text-align:right; }
.nm { font-weight:500; white-space:nowrap; }
.id { font-family:"IBM Plex Mono",monospace; color:var(--accent); font-weight:500; }
.desc { color:var(--ink-2); font-size:13.5px; line-height:1.55; min-width:330px; }
.strong { font-weight:600; }
.sub { color:var(--muted); font-size:12.5px; }
tr.bench td { background:var(--surface-2); color:var(--ink-2); font-style:italic; }
table td.sev-hi { color:var(--bad); font-weight:600; font-style:normal; }
table td.sev-md { color:var(--warn); font-style:normal; }
table td.up { color:var(--good); font-weight:600; }
table td.down { color:var(--bad); }
.tag { font-family:"IBM Plex Mono",monospace; font-size:10.5px; letter-spacing:.06em;
  text-transform:uppercase; padding:3px 8px; border:1px solid var(--line-strong);
  border-radius:2px; white-space:nowrap; color:var(--ink-2); }
.t-momentum { border-color:var(--accent); color:var(--accent); }
.t-reversion { border-color:var(--warn); color:var(--warn); }
.t-hybrid { border-color:var(--good); color:var(--good); }
td.heat { text-align:center; color:var(--heat-ink); font-weight:500; }
.h-vhi{background:var(--h-vhi)} .h-hi{background:var(--h-hi)} .h-mid{background:var(--h-mid)}
.h-lo{background:var(--h-lo)} .h-vlo{background:var(--h-vlo)} .na{color:var(--muted)}
caption { caption-side:bottom; text-align:left; font-size:12.5px; color:var(--muted);
  padding:11px 13px; border-top:1px solid var(--line); }

figure { margin:26px 0; }
figure img { width:100%; max-width:100%; display:block; border:1px solid var(--line);
  background:#fff; border-radius:2px; }
figcaption { font-size:12.5px; color:var(--muted); margin-top:9px; line-height:1.5; }

.callout { border:1px solid var(--line); border-left:3px solid var(--warn);
  background:var(--surface); padding:20px 24px; margin:26px 0; border-radius:2px; }
.callout .eyebrow { color:var(--warn); }
.callout p:last-child { margin-bottom:0; }
ul { margin:0 0 16px; padding-left:20px; } li { margin-bottom:9px; }
code { font-family:"IBM Plex Mono",monospace; font-size:.88em; background:var(--surface-2);
  padding:1px 5px; border-radius:2px; }
pre { background:var(--surface); border:1px solid var(--line); padding:16px 18px;
  overflow-x:auto; font-family:"IBM Plex Mono",monospace; font-size:12.5px; line-height:1.6;
  border-radius:2px; }
pre code { background:none; padding:0; }
footer { border-top:1px solid var(--line); padding-top:22px; margin-top:66px;
  font-size:12.5px; color:var(--muted); }
@media (max-width:640px) { .wrap { padding:0 18px 60px; } h1 { font-size:34px; }
  .standfirst { font-size:17px; } }
</style>"""
