# Web Presentation Assets

This directory owns server-rendered presentation resources for the Django web client.

- `templates/webapp/` contains Django templates discovered through the repository-level template directory.
- `static/webapp/` contains static assets discovered through Django's `STATICFILES_DIRS`.
- `components/`, `themes/`, and `navigation/` will be introduced when reusable UI components, theme definitions, and navigation metadata have concrete owners.

Python request handlers, URL configuration, authentication integration, and Django app registration remain in `backend/webapp/`. This separation keeps the presentation layer at the repository root without moving or renaming the Django app.

No Node.js runtime, package manager, or frontend build step is required.