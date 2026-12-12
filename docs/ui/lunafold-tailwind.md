# SUPA Web UI — LunaFold and Tailwind

## Architecture

The web UI is Django server-rendered. Tailwind CSS v4 is the utility layer and
LunaFold is the semantic design system layered on top of it:

- `web/static/webapp/styles.css`: Tailwind source entry and template scanning.
- `web/static/webapp/custom.css`: LunaFold tokens, light/dark palettes, typography,
  controls, navigation, panels, tables, forms, responsive layouts, and landing-page
  components.
- `web/static/webapp/app.css`: compiled CSS artifact committed to Git and served
  through Django staticfiles.
- `web/static/webapp/platform.js`: progressive enhancement for theme switching,
  sidebar collapse, password visibility, submit feedback, and confirmation prompts.
- `web/templates/webapp/_theme_init.html`: applies saved/system theme before
  first paint.

The Django runtime does not require Node.js, npm, a frontend development server,
or a client-side application framework. The generated stylesheet is committed,
so running Django does not trigger a frontend build. If the source CSS or Tailwind
utility usage changes, regenerate and commit `app.css` using the pinned Tailwind
CSS v4 CLI in an asset-authoring environment.

## Template integration

The shared tenant workspace layout is `web/templates/webapp/base.html`.
Platform administration uses `web/templates/webapp/platform/base.html` and
inherits the same tokens, controls, theme behavior, and responsive navigation.
Landing, login, workspace dashboard, tenant switch/settings, and Platform Admin
tenant pages use the same design system. Bootstrap stylesheets and Bootstrap
utility/component classes are not part of the supported UI contract.

## Design tokens

LunaFold semantic tokens are defined in `custom.css` and mapped to Tailwind
theme names: canvas, surface, surface-raised, text, text-muted, line, accent,
accent-ink, signal, and warning. Typography uses Space Grotesk for headings,
Inter for interface text, and IBM Plex Mono for identifiers and metrics.

Both light and dark themes are supported. Explicit user preference is stored as
`supa-theme`; first visit follows the operating-system preference. Keyboard
focus indicators and reduced-motion preferences are respected.

## Verification

CI should verify that:

- Rendered public and Platform Admin pages reference `/static/webapp/app.css`.
- No Bootstrap stylesheet or Bootstrap class contract is emitted by these pages.
- The compiled CSS contains required LunaFold tokens and component selectors.
- Existing permission, tenant lifecycle, and audit behavior remains unchanged.

Run locally:

```bash
python backend/manage.py check
pytest -c backend/pytest.ini backend/webapp
```
