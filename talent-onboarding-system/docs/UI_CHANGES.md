# UI redesign (3 Dec 2026)

The colour scheme was revised the same day: the first indigo and gradient version was replaced by the flat navy palette described below.

A visual refresh and responsive overhaul. No routes, form field names, or backend logic changed; all 4 tests in `tests/test_flow.py` still pass.

## Look and feel
- New design system in `app/static/css/app.css`: a restrained, flat palette. Neutral grey background, white cards with thin borders and 8px corners, one muted navy brand colour (`#1f4e79`) and no gradients. Status badges are small tags. Tables are cleaner, inputs and buttons are larger and easier to tap, and selects, search boxes and file uploads have custom styling.
- Light sidebar with a highlighted active link.
- Dashboard KPIs are now individual tiles with icons.
- Careers site has a plain white header band and the job listings are cards. The login page has a solid navy side panel.
- Offer letter, onboarding portal, scheduling and tracking pages restyled to match.
- Email templates, the favicon and the offer-letter PDF use the same navy brand colour (emails already stored in the outbox keep their old colour).

## Responsive behaviour
- Under 960px the sidebar becomes a slide-out drawer opened from a top bar with a menu button (closes on tap outside, the X button, or Esc).
- Under 760px every data table turns into stacked cards with column labels, forms go single-column, filter bars and tab strips adapt (tabs scroll sideways), the job pipeline kanban scrolls column by column, and action buttons go full-width.
- Fixed pixel widths that broke small screens were removed (outbox split view, offer PDF preview, onboarding review form).

## Files changed
- `app/static/css/app.css` (rewritten), `app/static/js/app.js` (drawer + table labels)
- Templates: `base.html` (favicon colour), `staff/layout.html`, `public/layout.html`, `login.html`, `staff/dashboard.html`, `staff/outbox.html`, `staff/offer_detail.html`, `staff/onboarding_detail.html`, `staff/interviews_list.html`, `public/careers.html`, `public/job.html`, `emails/*`
- `app/services/offers.py`: PDF brand colour only

Originals of every changed file are in `_ui_backup_2026-12-03/` at the project root.
