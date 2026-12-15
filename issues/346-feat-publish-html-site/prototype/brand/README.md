# Tassall — refined comparison logo

This revision simplifies the approved two-line chart concept. The blue path has two bends (rise, plateau, rise); the red path has three bends (dip, recovery, plateau, rise). Both share the same starting point. The axes remain thinner than the colored paths, and the entire Tassall wordmark uses one navy color and weight.

These are simplified logo paths, not an exact rendering of investment performance. The preceding curve study used the supplied ADM and SPY histories rebased together at June 30, 2000. This refinement preserves the visual idea of divergence while removing most data detail.

## Files

- `tassall-chart-logo.svg`: horizontal logo for light surfaces; transparent background.
- `tassall-chart-logo-dark.svg`: horizontal logo for dark surfaces; transparent background.
- `tassall-chart-mark.svg`: standalone chart symbol for light surfaces.
- `tassall-chart-mark-dark.svg`: standalone chart symbol for dark surfaces.
- `tassall-chart-favicon.svg`: slightly heavier strokes for small sizes; automatically switches colors with the system appearance preference.

The logo lettering is outlined DM Sans Bold. No font installation or external download is required. The source typeface license is included.

## Colors

| Element | Light surfaces | Dark surfaces |
| --- | --- | --- |
| Wordmark and axes | #172D3D | #E7EDF3 |
| Blue line | #2878D0 | #79BCF1 |
| Red line | #D65A47 | #F18B78 |

The standalone mark uses a 160 × 144 view box. The horizontal logo uses a 272 × 68 view box. Set either width or height and preserve the aspect ratio. A header height of 32–40 px is a reasonable starting point for the complete logo. Use the standalone mark for an icon.

## Use in the report header

Place the files in the report's assets folder and use the appropriate relative path. For a root-level report, the existing brand link can contain:

```html
<a class="brand" href="index.html">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/tassall-chart-logo-dark.svg">
    <img src="assets/tassall-chart-logo.svg" alt="Tassall" width="144" height="36">
  </picture>
</a>
```

For reports in the models subfolder, use `../assets/` and `../index.html`.

If the original proposed theme with the three-block T is loaded, remove its generated symbol when using the complete logo image:

```css
body.viz-root header.site .brand::before { content: none; }
body.viz-root header.site .brand picture,
body.viz-root header.site .brand img { display: block; }
```

The original proposal's T icon is superseded by this chart mark. The report files and repository have not been changed by this logo refinement.
