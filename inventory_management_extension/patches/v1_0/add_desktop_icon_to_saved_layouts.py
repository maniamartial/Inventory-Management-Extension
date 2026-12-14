"""Write the app's tile into the ``Desktop Layout`` rows that predate it.

Sites that installed this app before it shipped a workspace - or before install knew about saved
layouts - hold a correct ``Desktop Icon`` row that their users still cannot see: the grid paints
the layout a user saved, and those layouts name only the icons of the apps installed at the time.
Run once per site. After this the layout belongs to the user again, so nothing re-adds the tile.
"""

import frappe

from inventory_management_extension.setup.desktop_icon import (
	add_desktop_icon_to_saved_layouts,
	sync_inventory_management_extension_desktop_icon,
)


def execute():
	# Repoints a row an older build left on the tracker route, so the patch fixes where the tile
	# goes as well as whether it is drawn.
	sync_inventory_management_extension_desktop_icon()

	if add_desktop_icon_to_saved_layouts():
		frappe.db.commit()  # nosemgrep
		# Both caches the desk reads a grid out of; see `_drop_desktop_cache` in the module.
		frappe.cache.delete_key("desktop_icons")
		frappe.cache.delete_key("bootinfo")
