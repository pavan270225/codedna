# CodeDNA Dashboard — Design System

## Overview

This design system provides a consistent, accessible, and responsive UI foundation for the CodeDNA Dashboard. Built with **Tailwind CSS v4** and custom CSS layers, it uses CSS variables for theming and design tokens.

---

## Design Tokens

### Colors

| Token | Light Value | Usage |
|-------|-------------|-------|
| `--color-primary` | `#2563eb` | Primary actions, links, focus states |
| `--color-primary-hover` | `#1d4ed8` | Hover states for primary |
| `--color-primary-light` | `#dbeafe` | Badge backgrounds, subtle accents |
| `--color-secondary` | `#64748b` | Secondary actions |
| `--color-success` | `#16a34a` | Success states, human code |
| `--color-success-light` | `#dcfce7` | Success badges |
| `--color-warning` | `#f59e0b` | Warning states, AI-modified |
| `--color-warning-light` | `#fef3c7` | Warning badges |
| `--color-error` | `#dc2626` | Error states, destructive actions |
| `--color-error-light` | `#fee2e2` | Error badges |

| Token | Light Value | Usage |
|-------|-------------|-------|
| `--color-bg-primary` | `#ffffff` | Card backgrounds, inputs |
| `--color-bg-secondary` | `#f8fafc` | Page background |
| `--color-bg-tertiary` | `#f1f5f9` | Hover states, table striping |
| `--color-bg-inverse` | `#0f172a` | Dark mode inverse |

| Token | Light Value | Usage |
|-------|-------------|-------|
| `--color-text-primary` | `#0f172a` | Primary text |
| `--color-text-secondary` | `#334155` | Secondary text |
| `--color-text-muted` | `#64748b` | Muted/placeholder text |
| `--color-text-inverse` | `#f8fafc` | Text on dark backgrounds |

| Token | Light Value | Usage |
|-------|-------------|-------|
| `--color-border-light` | `#e2e8f0` | Default borders |
| `--color-border-medium` | `#cbd5e1` | Input borders, stronger dividers |
| `--color-border-focus` | `#2563eb` | Focus rings |

### Typography

| Token | Value | Usage |
|-------|-------|-------|
| `--font-sans` | System UI stack | Body text, UI |
| `--font-mono` | Monospace stack | Code, line numbers |
| `--text-xs` | `0.75rem` | Captions, badges |
| `--text-sm` | `0.875rem` | Small text, labels |
| `--text-base` | `1rem` | Body text |
| `--text-lg` | `1.125rem` | Large body |
| `--text-xl` | `1.25rem` | H4, card titles |
| `--text-2xl` | `1.5rem` | H3 |
| `--text-3xl` | `1.875rem` | H2 |
| `--text-4xl` | `2.25rem` | H1 |

| Token | Value |
|-------|-------|
| `--font-normal` | `400` |
| `--font-medium` | `500` |
| `--font-semibold` | `600` |
| `--font-bold` | `700` |

### Spacing

| Token | Value |
|-------|-------|
| `--space-1` | `0.25rem` (4px) |
| `--space-2` | `0.5rem` (8px) |
| `--space-3` | `0.75rem` (12px) |
| `--space-4` | `1rem` (16px) |
| `--space-5` | `1.25rem` (20px) |
| `--space-6` | `1.5rem` (24px) |
| `--space-8` | `2rem` (32px) |
| `--space-10` | `2.5rem` (40px) |
| `--space-12` | `3rem` (48px) |
| `--space-16` | `4rem` (64px) |
| `--space-20` | `5rem` (80px) |

### Border Radius

| Token | Value |
|-------|-------|
| `--radius-sm` | `0.25rem` (4px) |
| `--radius-md` | `0.375rem` (6px) |
| `--radius-lg` | `0.5rem` (8px) |
| `--radius-xl` | `0.75rem` (12px) |
| `--radius-full` | `9999px` |

### Shadows

| Token | Value |
|-------|-------|
| `--shadow-sm` | `0 1px 2px 0 rgb(0 0 0 / 0.05)` |
| `--shadow-md` | `0 4px 6px -1px rgb(0 0 0 / 0.1)` |
| `--shadow-lg` | `0 10px 15px -3px rgb(0 0 0 / 0.1)` |
| `--shadow-xl` | `0 20px 25px -5px rgb(0 0 0 / 0.1)` |

### Transitions

| Token | Value |
|-------|-------|
| `--transition-fast` | `150ms ease` |
| `--transition-normal` | `200ms ease` |
| `--transition-slow` | `300ms ease` |

---

## Component Classes

### Layout

```css
.container          /* Max-width 80rem, centered, px-4 */
```

### Card

```css
.card               /* White bg, border, rounded-lg, shadow-sm, hover shadow-md */
.card-header        /* px-6 py-4, border-bottom */
.card-title         /* text-lg font-semibold */
.card-content       /* p-6 */
```

### Buttons

```css
.btn                /* Base: inline-flex, gap-2, px-4 py-2, rounded-md, font-medium */
.btn-primary        /* Primary action: blue bg, white text */
.btn-secondary      /* Secondary: white bg, gray border */
.btn-ghost          /* Ghost: transparent bg, text only */
.btn-danger         /* Destructive: red bg, white text */
.btn-sm             /* Small: px-3 py-1, text-xs */
.btn-lg             /* Large: px-6 py-3, text-base */
```

### Form

```css
.input              /* Full width, px-3 py-2, border, rounded-md, focus ring */
.label              /* Block, text-sm font-medium, mb-1 */
```

### Badges

```css
.badge              /* Inline-flex, px-2 py-1, text-xs, font-medium, rounded-full */
.badge-primary      /* Blue bg, blue text */
.badge-success      /* Green bg, green text */
.badge-warning      /* Yellow bg, yellow text */
.badge-error        /* Red bg, red text */
.badge-neutral      /* Gray bg, gray text */
```

---

## Responsive Breakpoints

Mobile-first approach with Tailwind's default breakpoints:

| Breakpoint | Class Prefix | Min Width |
|------------|--------------|-----------|
| Mobile     | (none)       | 0px       |
| Small      | `sm:`        | 640px     |
| Medium     | `md:`        | 768px     |
| Large      | `lg:`        | 1024px    |
| X-Large    | `xl:`        | 1280px    |
| 2X-Large   | `2xl:`       | 1536px    |

### Grid Patterns Used

```tsx
// Stat cards: 1 col mobile → 2 col sm → 4 col lg
<div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">

// Main content: stacked mobile → 1/3 split lg
<div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
```

---

## Animation Utilities

```css
.animate-fade-in      /* Opacity 0→1, 200ms */
.animate-slide-up     /* TranslateY(8px)→0 + fade, 200ms */
.animate-slide-down   /* TranslateY(-8px)→0 + fade, 200ms */
```

---

## Accessibility

- `:focus-visible` rings on all interactive elements
- Semantic HTML structure (header, main, table, th/td)
- Color contrast meets WCAG AA (4.5:1 minimum)
- Text wrapping: `.text-balance` for headlines
- Reduced motion: animations respect `prefers-reduced-motion` (add if needed)

---

## Dark Mode (Future)

Tokens are structured for dark mode. Add to `index.css`:

```css
@media (prefers-color-scheme: dark) {
  @theme {
    --color-bg-primary: #1e293b;
    --color-bg-secondary: #0f172a;
    --color-bg-tertiary: #1e293b;
    --color-text-primary: #f8fafc;
    --color-text-secondary: #e2e8f0;
    --color-text-muted: #94a3b8;
    --color-border-light: #334155;
    --color-border-medium: #475569;
  }
}
```

---

## Usage in Components

```tsx
// Use design tokens via CSS variables
<div className="card">
  <div className="card-header">
    <h3 className="card-title">Title</h3>
  </div>
  <div className="card-content">
    <p className="text-text-secondary">Content</p>
    <button className="btn btn-primary">Action</button>
  </div>
</div>

// Or inline styles for dynamic colors
<div style={{ backgroundColor: `${color}20`, color }} />
```

---

## File Structure

```
src/
├── index.css          # All design tokens + component classes
├── App.tsx            # Main app with responsive layout
├── components/
│   ├── StatCard.tsx   # Stat display card
│   └── RatioChart.tsx # Pie chart with tooltip
└── types.ts           # TypeScript interfaces
```

---

## Extending the System

### Add New Color

```css
/* In @theme block in index.css */
--color-brand: #your-color;
--color-brand-light: #your-light-variant;
```

```css
/* In @layer components */
.badge-brand {
  background: var(--color-brand-light);
  color: var(--color-brand);
}
```

### Add New Component

```css
/* In @layer components */
.my-component {
  /* Use design tokens */
  padding: var(--space-4);
  background: var(--color-bg-primary);
  border-radius: var(--radius-lg);
}
```

### Add Responsive Utility

```css
/* In @layer utilities */
.my-responsive {
  /* Mobile first */
  display: flex;
  flex-direction: column;
}

@media (min-width: 768px) {
  .my-responsive {
    flex-direction: row;
  }
}
```

---

## Build Output

- CSS: ~18 KB gzipped (includes all tokens + components)
- Tree-shaken: Only used classes included
- Zero runtime overhead