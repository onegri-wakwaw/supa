# Web presentation

The root `web/` directory owns the server-rendered presentation layer while Django application behavior remains in `backend/webapp/`.

- `templates/`: Django templates, retaining the `webapp/...` template namespace.
- `static/`: static assets served through Django's staticfiles finders.
- `components/`: reusable template partials and presentation components.
- `themes/`: theme tokens and theme-specific stylesheets.
- `navigation/`: navigation definitions and presentation metadata.

The web client remains Django server-rendered with progressive enhancement. No Node.js build chain or frontend package manager is required. Backend URL routing, views, permissions, and tenant checks remain in the Django app.
