---
name: Technical Industrial Engine
colors:
  surface: '#131314'
  surface-dim: '#131314'
  surface-bright: '#39393a'
  surface-container-lowest: '#0e0e0f'
  surface-container-low: '#1c1b1c'
  surface-container: '#201f20'
  surface-container-high: '#2a2a2b'
  surface-container-highest: '#353436'
  on-surface: '#e4e2e3'
  on-surface-variant: '#c3c7cb'
  inverse-surface: '#e5e2e3'
  inverse-on-surface: '#313031'
  outline: '#8d9195'
  outline-variant: '#43474b'
  surface-tint: '#b5c9d8'
  primary: '#d1e5f4'
  on-primary: '#20333e'
  primary-container: '#b5c9d8'
  on-primary-container: '#425561'
  inverse-primary: '#4e616e'
  secondary: '#3de273'
  on-secondary: '#003915'
  secondary-container: '#00c55a'
  on-secondary-container: '#004a1e'
  tertiary: '#ffdcc1'
  on-tertiary: '#412c18'
  tertiary-container: '#e3c0a4'
  on-tertiary-container: '#674d37'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#d1e5f5'
  primary-fixed-dim: '#b5c9d8'
  on-primary-fixed: '#091e29'
  on-primary-fixed-variant: '#364955'
  secondary-fixed: '#66ff8e'
  secondary-fixed-dim: '#3de273'
  on-secondary-fixed: '#002109'
  on-secondary-fixed-variant: '#005322'
  tertiary-fixed: '#ffdcc1'
  tertiary-fixed-dim: '#e3c0a4'
  on-tertiary-fixed: '#2a1706'
  on-tertiary-fixed-variant: '#5a422d'
  background: '#131314'
  on-background: '#e5e2e3'
  surface-variant: '#353436'
  surface-lowest: '#0d0e0f'
  surface-low: '#1b1c1c'
  surface-mid: '#1f2020'
  surface-high: '#292a2b'
  surface-highest: '#343536'
  border-subtle: rgba(67, 71, 75, 0.4)
typography:
  headline-h1:
    fontFamily: Space Grotesk
    fontSize: 60px
    fontWeight: '700'
    lineHeight: '1.1'
    letterSpacing: -0.01em
  headline-h1-mobile:
    fontFamily: Space Grotesk
    fontSize: 36px
    fontWeight: '700'
    lineHeight: '1.2'
  headline-h2:
    fontFamily: Space Grotesk
    fontSize: 40px
    fontWeight: '700'
    lineHeight: '1.2'
    letterSpacing: -0.01em
  headline-h2-mobile:
    fontFamily: Space Grotesk
    fontSize: 28px
    fontWeight: '700'
    lineHeight: '1.2'
  headline-h3:
    fontFamily: Space Grotesk
    fontSize: 24px
    fontWeight: '700'
    lineHeight: '1.3'
  body-md:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: '1.6'
  body-sm:
    fontFamily: Inter
    fontSize: 15px
    fontWeight: '400'
    lineHeight: '1.6'
  label-mono:
    fontFamily: JetBrains Mono
    fontSize: 14px
    fontWeight: '500'
    lineHeight: '1.4'
  caption:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '400'
    lineHeight: '1.4'
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  container-max: 1280px
  gutter-desktop: 24px
  gutter-mobile: 16px
  unit-xs: 4px
  unit-sm: 8px
  unit-md: 16px
  unit-lg: 24px
  unit-xl: 32px
  touch-target: 44px
---

## Brand & Style

The design system is engineered for **Technical Industrial** utility, prioritizing speed, autonomous data processing, and information density. It evokes an emotional response of precision and verifiable intelligence, moving away from decorative marketing aesthetics toward a functional "log-driven" experience. The interface should feel like a high-performance instrument—authoritative, direct, and transparent.

The visual style is **Modern Minimalist with Brutalist influences**, characterized by:
- A strict dark-only theme to maintain focus and reduce eye strain during high-utility tasks.
- High-contrast accents (Emerald and Ice Blue) against deep slate surfaces to define clear action hierarchies.
- A heavy reliance on monospace typography for data integrity, making AI-generated content feel like structured system output rather than casual prose.
- **Strict Rule:** No human imagery or emoji icons are permitted. All iconography must be technical, geometric, and delivered via inline SVGs.

## Colors

The color system utilizes a layered "Surface-to-On-Surface" model to create depth in a dark-only environment. 

- **Primary (Ice Blue):** Reserved for brand links, secondary actions, and slate badges.
- **Secondary (Emerald):** The "Action" color. Used for success states, financial data, "Hot" status indicators, and primary CTAs. It represents momentum and validation.
- **Tertiary (Copper):** An accent color for "Warm" status, reviews, and nurturing sequences.
- **Surface Strategy:** Depth is communicated through color shifting rather than traditional lighting. `--surface-lowest` is the foundation, while `--surface-highest` is used for interactive hover states and modals.
- **Status Mapping:** Colors are functionally mapped—Emerald is always "Success/Hot", Copper is "Review/Warm", and Red is "Destructive/Error."

## Typography

The typographic hierarchy is split into three distinct functional roles:
1. **Display:** Space Grotesk provides a geometric, modern industrial feel for all headers. Large headers (h1/h2) utilize negative letter spacing to maintain a tight, technical look.
2. **Interface & Body:** Inter is used for high legibility in descriptions and UI controls.
3. **Data Mono:** JetBrains Mono is the designated "Evidence" font. Use it for all numeric data, timestamps, AI transcripts, and scores to reinforce the system's analytical nature.

**Responsive Note:** Use the `clamp` based sizes for h1 and h2 to ensure the hierarchy scales fluidly from mobile to desktop.

## Layout & Spacing

This design system uses a **Fixed Grid** approach for its primary container while maintaining fluid internal gutters. 

- **The Container:** Content is centered within a maximum width of 1280px.
- **The Grid:** A 12-column grid is standard for desktop. Elements reflow to a single column on mobile (< 768px).
- **Rhythm:** Spacing follows a linear 8px scale (with 4px for micro-adjustments). Use `unit-lg` (24px) as the default padding for cards and sections to ensure breathing room in data-heavy views.
- **Accessibility:** All interactive targets must maintain a minimum `touch-target` of 44px to accommodate rapid navigation on mobile devices.

## Elevation & Depth

Hierarchy is established through **Tonal Layering** and subtle atmospheric effects:
- **Surface Stacking:** Backgrounds start at the darkest hex. As elements become more "elevated" or interactive (like cards or modals), the background color lightens (Surface-Low to Surface-High).
- **Shadows:** Cards use a deep, diffused shadow (`0 4px 20px rgba(0,0,0,0.4)`) to separate from the base surface. Modals use a more aggressive shadow to create a distinct focus layer.
- **Backdrop Blur:** Navbars and modal backdrops utilize an 8px blur with 75% opacity to maintain context while focusing the user.
- **Glow Effects:** Primary buttons (Emerald) utilize a subtle glow on hover (`rgba(65,229,117,0.15)`) to simulate light emission from a technical display.

## Shapes

The shape language is controlled and functional, using varied radii to distinguish between UI roles:
- **Micro (4px):** Used for inputs like checkboxes and radio buttons where precision is key.
- **Standard (8px):** The default for buttons and form inputs.
- **Container (12px):** Used for cards and primary content areas.
- **Pill (9999px):** Exclusively reserved for status badges and tags (e.g., Lead Quality chips).

Borders are generally 1px hairlines. High-priority elements (like "Hot" cards) may use a 3px accent border on the left edge to grab attention without breaking the grid.

## Components

### Buttons
- **Primary (.btn-primary):** Filled with Emerald (`--color-secondary`), text in dark green (`--color-on-secondary`). Bold, high-contrast, used for the main conversion.
- **Secondary (.btn-secondary):** Outlined or subtly filled using Ice Blue (`--color-primary`).
- **Interaction:** Fast 150ms transitions on hover, with a subtle glow for primary actions.

### Cards & Badges
- **Cards (.card):** Surface-Low background, 12px radius, hairline border.
- **Card Highlight:** Includes a 3px left-border using the secondary or tertiary color to denote status.
- **Pills:** Fully rounded badges using `JetBrains Mono` for text. The background color of the pill signifies the data state (Emerald = Success/Hot).

### Input Fields
- **Style:** Surface-Mid background with a 1px outline. 8px radius. 
- **Focus:** 2px solid Emerald border.

### Data Visuals
- **Score Bars:** Instead of continuous progress bars, use a 10-segment segmented bar to reinforce the technical rubric of the engine.
- **Icons:** 1.5px to 2px stroke weight. Inline SVGs only. No fills, except for active states.