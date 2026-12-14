# Copyright (c) 2026, nei and contributors
# For license information, please see license.txt

"""Keep this app's green logistics tile on the desk, on every site.

The desk paints an app's tile from one of two places, depending on
``Desktop Settings.desktop_page``:

* ``Apps`` (the v16 default) - from the ``add_to_apps_screen`` hook in ``hooks.py``, which names
  ``app_logo_url``. Nothing to sync here: the hook is read on every boot.
* ``Desktop Icons`` - from the ``Desktop Icon`` row an app is seeded with when it is installed
  (``create_desktop_icons_from_installed_apps`` runs once per app), falling back to the mark the
  app ships under ``public/icons/desktop_icons/<style>/``. A site that installed this app before
  the hook named any artwork keeps a row without a ``logo_url`` for good, so this hook repairs the
  row on every install and migrate.
* The grid itself paints a user's saved ``Desktop Layout``, not the boot payload, so a tile added
  after someone arranged their grid stays invisible until the layout names it. Install writes the
  entry for the layouts already there, and ``patches/v1_0`` does the same for sites that installed
  before that was part of install.

Wired up in ``hooks.py``: ``after_install`` and ``after_migrate`` run the sync, and
``Desktop Settings.on_update`` runs it plus the layout backfill when the desk is switched to the
grid. Idempotent, and the sync does nothing on an ``Apps``-mode site, which holds no icon rows at
all.
"""

import json

import frappe
from frappe.desk.doctype.desktop_settings.desktop_settings import DESKTOP_ICONS, is_desktop_icons_page

APP_NAME = "inventory_management_extension"

#: ``Desktop Icon`` is autonamed from ``label``, so this doubles as the row's name.
APP_TITLE = "Inventory Management Extension"

#: The mark, as a path the desk can load. It is the same file as ``app_logo_url`` in
#: ``hooks.py``; changing the artwork in place only needs a rebuild (``bench build``) and a
#: ``Desktop Icon.logo_url`` that already points here keeps working.
APP_ICON_URL = "/assets/inventory_management_extension/icons/inventory_management_extension.svg"

#: Kept in step with ``add_to_apps_screen`` in ``hooks.py``: the app's tile opens the workspace
#: shipped in ``<module>/workspace/``, which carries the tracker and the module's other screens.
APP_ROUTE = "/desk/inventory-management-extension"

#: What the row must hold for the desk to paint the shipped tile and open the shipped workspace.
#: Repairing only ``logo_url`` left rows seeded by an older build pointing at a route that no
#: longer leads anywhere, so every field the row is derived from is checked.
EXPECTED_VALUES = {"logo_url": APP_ICON_URL, "link": APP_ROUTE, "link_type": "External"}


def sync_inventory_management_extension_desktop_icon():
	"""Create or repair the app's ``Desktop Icon`` row so the grid paints the shipped tile."""
	if _ensure_icon():
		_commit_and_clear_cache()


def _ensure_icon() -> bool:
	"""Create the row if the site has none, else repair the fields the tile is derived from.

	Returns whether it wrote anything, so a caller that has to commit - or refuse to - knows if
	there is anything to commit. It never commits itself: it also runs inside a save, where
	``Document.hook`` disables transaction control, and a commit there would be silently ignored.
	"""
	if not is_desktop_icons_page():
		return False

	# The app's own tile, plus a tile a workspace of this module generated under the app's title.
	# Other workspaces of the module keep whatever artwork they were given.
	icon_names = frappe.get_all(
		"Desktop Icon",
		filters={"app": APP_NAME},
		or_filters=[["icon_type", "=", "App"], ["label", "=", APP_TITLE]],
		pluck="name",
	)

	if not icon_names:
		# Any icon type can hold the label, since the label is the docname. Adopt that row
		# instead of failing on the unique name.
		if not frappe.db.exists("Desktop Icon", APP_TITLE):
			_create_desktop_icon()
			return True
		icon_names = [APP_TITLE]

	stale = []
	for name in icon_names:
		current = frappe.db.get_value("Desktop Icon", name, list(EXPECTED_VALUES), as_dict=True)
		if {field: current[field] for field in EXPECTED_VALUES} != EXPECTED_VALUES:
			stale.append(name)

	for name in stale:
		frappe.db.set_value("Desktop Icon", name, EXPECTED_VALUES)

	return bool(stale)


#: The fields a saved layout entry carries. A layout names the tile and the boot payload fills in
#: the rest when the two are merged, so the entry mirrors a ``Desktop Icon`` row rather than
#: inventing a shape of its own.
LAYOUT_ICON_FIELDS = (
	"label",
	"bg_color",
	"link",
	"link_type",
	"app",
	"icon_type",
	"parent_icon",
	"icon",
	"link_to",
	"idx",
	"standard",
	"logo_url",
	"hidden",
	"name",
	"restrict_removal",
	"icon_image",
)


def add_desktop_icon_to_saved_layouts():
	"""Name the app's tile in every saved ``Desktop Layout`` that predates it.

	The grid paints a user's saved layout, not the boot payload: ``desktop_icons.bundle.js``
	maps the stored layout through the icons boot sends, so an entry the layout does not name is
	never drawn, however good the ``Desktop Icon`` row is. Every site whose users arranged their
	grid before this app was installed therefore needs the entry written once. Install does this
	for a fresh grid, the ``v1_0`` patch does it for the users already there, and switching the
	desk to the grid does it for a site that switched after this was written. Nothing re-adds the
	tile outside those three moments, so a user who removes it keeps it removed.

	It works whatever the site's current page is: a layout is only read while the grid is on, so
	writing into one costs nothing on an ``Apps``-mode site and means the tile is there when the
	site switches. Only a site with no row at all is skipped, which is what an ``Apps``-mode site
	that never had one looks like.

	Entries already naming the tile - by name or by label - are left untouched, which is what
	keeps the call idempotent. Returns the layouts it wrote, for the caller to commit.
	"""
	if not frappe.db.exists("Desktop Icon", APP_TITLE):
		return []

	row = frappe.db.get_value("Desktop Icon", APP_TITLE, LAYOUT_ICON_FIELDS, as_dict=True)
	entry = {field: row[field] for field in LAYOUT_ICON_FIELDS}
	entry["child_icons"] = []

	updated = []
	for layout_name in frappe.get_all("Desktop Layout", pluck="name"):
		icons = json.loads(frappe.db.get_value("Desktop Layout", layout_name, "layout") or "[]")
		if any(
			icon.get("name") == entry["name"] or icon.get("label") == entry["label"] for icon in icons
		):
			continue

		icons.append(entry)
		frappe.db.set_value("Desktop Layout", layout_name, "layout", json.dumps(icons, default=str))
		updated.append(layout_name)

	return updated


def sync_on_desktop_settings_update(doc, method=None):
	"""Give the app its place in a grid the desk has just switched on.

	``Desktop Settings.desktop_page`` is the switch, and core seeds the grid from an after-commit
	job that stops at the first installed app without an ``add_to_apps_screen`` hook - it reads
	``app_details[0]["route"]`` unguarded - so whether this app gets a row at all depends on what
	else the site has installed. Doing it here as well makes the switch deterministic, and the
	layouts matter as much as the row: a grid arranged before the app arrived draws only the icons
	its layout names, so the tile would stay invisible without the second call.

	Gated on the change so a later save of the same page (an icon-style change, say) leaves a user
	who has removed the tile alone. Wired to ``Desktop Settings.on_update`` in ``hooks.py``.
	"""
	if doc.desktop_page != DESKTOP_ICONS or not doc.has_value_changed("desktop_page"):
		return

	# Commits are refused for the length of a save (``Document.hook`` disables transaction control
	# around every doc event), so the rows this writes land with the settings save and only the
	# cache waits for it: another user booting in between would otherwise cache the old grid.
	wrote = _ensure_icon()
	if add_desktop_icon_to_saved_layouts():
		wrote = True
	if wrote:
		frappe.db.after_commit.add(_drop_desktop_cache)


def _create_desktop_icon():
	icon = frappe.new_doc("Desktop Icon")
	icon.label = APP_TITLE
	icon.icon_type = "App"
	icon.link_type = "External"
	icon.link = APP_ROUTE
	icon.logo_url = APP_ICON_URL
	icon.app = APP_NAME
	# Core seeds app icons numbered in install order, so append rather than pin to 0: a second row
	# sharing the first icon's index would order against the Framework tile arbitrarily.
	existing = frappe.get_all("Desktop Icon", filters={"icon_type": "App"}, pluck="idx")
	icon.idx = max(existing) + 1 if existing else 0
	icon.save(ignore_permissions=True)

	# A grid someone already arranged does not draw a row it has never heard of, and this is the
	# one moment the app may say so: from here on the layout is the user's to keep.
	add_desktop_icon_to_saved_layouts()


def _commit_and_clear_cache():
	# Commit before dropping the cache: a later `after_migrate` hook that raises rolls the migrate
	# back, and the cache must not be cleared for a value that never landed.
	frappe.db.commit()
	_drop_desktop_cache()


def _drop_desktop_cache():
	# Two caches stand between a written row and the user's grid: the rows themselves
	# (`frappe.cache.hget("desktop_icons", user)`) and the per-user boot payload that carries the
	# copy the page merges its layout against. Core's own `clear_every_users_desktop_icons` drops
	# both, and so must this: `db.set_value` never runs `Desktop Icon.on_update`.
	frappe.cache.delete_key("desktop_icons")
	frappe.cache.delete_key("bootinfo")

