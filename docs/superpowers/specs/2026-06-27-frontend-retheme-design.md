# Frontend Retheme Design — مجمع التأهيل
**Date:** 2026-06-27  
**Scope:** Pure CSS retheme of `static/css/style.css`. No HTML, template, or Python changes.

---

## Goal
Modernize the visual feel to **bold & premium** while keeping all functionality, class names, density, and layout identical. One file changes: `style.css`.

---

## Design Decisions

| Dimension | Current | New |
|---|---|---|
| Feel | Competent but generic | Bold & premium, enterprise SaaS |
| Sidebar | Dark (`#111827`→`#1f2937` gradient) | White (`#ffffff`), right border |
| Topbar | Light white, inset | Full-width dark (`#0f172a`) |
| Primary accent | Cyan `#0891b2` | Indigo `#4f46e5` |
| Card treatment | Light shadow, subtle border | Stronger shadow, no border |
| Density | Current | Unchanged |

---

## Section 1: Color System

```css
/* Core */
--primary:       #4f46e5;   /* Indigo 600 */
--primary-dark:  #4338ca;   /* Indigo 700 */
--primary-light: #6366f1;   /* Indigo 500 */
--primary-50:    #eef2ff;   /* Indigo 50 — tint for active states */
--primary-100:   #e0e7ff;   /* Indigo 100 — chip backgrounds */

/* Semantic (unchanged) */
--success: #059669;
--warning: #d97706;
--danger:  #dc2626;
--info:    #0284c7;   /* shifted from electric blue to sky-600 */

/* Page & surfaces */
--bg:          #f1f5f9;   /* Slate 100 — blue-tinted page bg */
--topbar-bg:   #0f172a;   /* Slate 900 — full-width dark topbar */
--sidebar-bg:  #ffffff;
--sidebar-border: #e2e8f0;

/* Text */
--text-primary:   #0f172a;  /* Slate 900 */
--text-secondary: #64748b;  /* Slate 500 */
--text-muted:     #94a3b8;  /* Slate 400 */

/* Shadows — dark-tinted for premium depth */
--shadow-sm: 0 1px 2px rgba(15,23,42,.05);
--shadow:    0 1px 3px rgba(15,23,42,.08), 0 4px 12px rgba(15,23,42,.05);
--shadow-md: 0 4px 16px rgba(15,23,42,.10), 0 2px  6px rgba(15,23,42,.06);
--shadow-lg: 0 20px 40px rgba(15,23,42,.12), 0 8px 16px rgba(15,23,42,.06);
```

---

## Section 2: Sidebar & Topbar

**Topbar:**
- Full viewport width (not inset by sidebar)
- `background: #0f172a`, text white
- Page title: white, `1.15rem`, `font-weight: 700`
- Action buttons: "ghost" variant — white text, `rgba(255,255,255,0.12)` bg, `rgba(255,255,255,0.2)` border
- Hamburger icon: white

**Sidebar:**
- `background: #ffffff`, `border-left: 1px solid #e2e8f0` (RTL)
- Header: logo square keeps indigo gradient, app name `#0f172a`, subtitle `#64748b`
- Nav section titles: `#94a3b8`, same size
- Nav item default: `#475569` text, transparent bg
- Nav item hover: `#0f172a` text, `#f8fafc` bg
- Nav item active: `border-right: 3px solid #4f46e5` (RTL strip), `#eef2ff` bg, `#4f46e5` text
- User footer: `#f8fafc` bg, dark text

---

## Section 3: Cards, Stat Cards & Tables

**Cards:**
- No border, shadow only (`--shadow`)
- Header divider: `#f1f5f9`
- Header `h2`: `#0f172a`

**Stat cards:**
- Icon gradients instead of flat colors:
  - primary: `linear-gradient(135deg, #4f46e5, #6366f1)`
  - success: `linear-gradient(135deg, #059669, #10b981)`
  - warning: `linear-gradient(135deg, #d97706, #f59e0b)`
  - danger:  `linear-gradient(135deg, #dc2626, #ef4444)`
  - info:    `linear-gradient(135deg, #0284c7, #0ea5e9)`
- Hover: `--shadow-md` + `translateY(-2px)`
- Value: `#0f172a`, label: `#64748b`

**Tables:**
- Header bg: `#f8fafc`, text: `#64748b`
- Row hover: `rgba(79,70,229,0.04)` — faint indigo wash

---

## Section 4: Buttons, Badges & Forms

**Buttons:**
- Primary: `#4f46e5`, shadow `0 1px 3px rgba(79,70,229,.3), 0 4px 12px rgba(79,70,229,.15)`
- Outline: border `#cbd5e1`, text `#334155`
- Topbar ghost: white text, `rgba(255,255,255,0.12)` bg, `rgba(255,255,255,0.2)` border

**Badges:**
- success: bg `#dcfce7` border `#86efac` text `#166534`
- warning: bg `#fef9c3` border `#fde047` text `#854d0e`
- danger:  bg `#fee2e2` border `#fca5a5` text `#991b1b`
- info:    bg `#e0f2fe` border `#7dd3fc` text `#075985`

**Forms:**
- Input focus: border `#4f46e5`, shadow `0 0 0 3px rgba(79,70,229,.15)`
- Everything else unchanged

**Progress bars:** Untouched — green/yellow/red carry clinical meaning.

---

## Section 5: Remaining Components

**Alerts** — right-border accent strip (RTL):
- success: bg `#f0fdf4`, border `4px solid #22c55e`, text `#15803d`
- error:   bg `#fef2f2`, border `4px solid #ef4444`, text `#991b1b`
- warning: bg `#fffbeb`, border `4px solid #f59e0b`, text `#92400e`
- info:    bg `#eff6ff`, border `4px solid #4f46e5`, text `#1d4ed8`

**Pagination:** Active page: `#4f46e5` bg, white text.

**Assessment record blocks:**
- Background: `#ffffff`, border `1px solid #f1f5f9`
- Record-center chip: bg `#e0e7ff`, text `#4338ca`

**Entry blocks (assessment form sections):**
- Background: `#ffffff`, border `1px solid #e2e8f0`
- Shadow: `0 1px 4px rgba(15,23,42,.05)`

**Session toast:** `#0f172a` bg (matches topbar).

---

## What Does NOT Change
- All class names
- All HTML/template files
- All spacing, padding, font sizes, density
- All functionality (htmx, forms, pagination, charts)
- Green/yellow/red progress bar colors
- Score gauge conic-gradient colors
- Print CSS rules
