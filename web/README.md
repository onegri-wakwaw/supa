# Web presentation

The root `web/` directory owns the Django server-rendered presentation layer. Views,
authorization, tenant resolution, and business decisions remain in `backend/webapp/`.

## Structure

- `templates/webapp/`: Django templates and role-specific layouts.
- `static/webapp/styles.css`: Tailwind CSS v4 authoring entry point.
- `static/webapp/custom.css`: LunaFold design tokens and reusable component patterns.
- `static/webapp/app.css`: compiled, committed stylesheet served by Django.
- `static/webapp/platform.js`: progressive enhancement only (theme and sidebar controls).
- `components/`: reusable presentation-only Django partials.
- `themes/`: design tokens and theme guidance.

## Runtime

The deployed and local Django application serves the committed `app.css` artifact.
No Node.js runtime, package manager, frontend server, or JavaScript framework is
required to run SUPA. Browser-side behavior is progressive enhancement; Django
remains responsible for rendering and authorization.

When changing Tailwind utilities or LunaFold CSS, update the source files and
regenerate `app.css` with the project's pinned Tailwind CSS v4 CLI in a dedicated
asset-authoring environment, then commit both source and compiled output. Never
remove the compiled artifact from source control: CI and deployment must not
depend on downloading frontend packages.

## Design rules

- Use semantic LunaFold tokens (`canvas`, `surface`, `text`, `line`,
  `accent`, `signal`, `warning`) rather than hard-coded colors.
- Use shared component classes such as `button`, `panel`, `stat-card`,
  `status-pill`, and `data-table`.
- Do not add Bootstrap, Tabler, or another competing CSS framework.
- Keep forms, links, and tables semantic and accessible; preserve keyboard focus
  and reduced-motion support.
- Theme preference is applied before first paint and can be changed by the
  shared theme control.
