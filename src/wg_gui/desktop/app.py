"""GTK 4 + libadwaita desktop frontend for wg-gui."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from wg_gui import __version__
from wg_gui.core import (
    WireGuardError,
    add_peer,
    create_tunnel,
    delete_tunnel,
    get_server_pubkey,
    get_tunnel_config,
    list_tunnels,
    peer_config_for_qr,
    remove_peer,
    tunnel_down,
    tunnel_status,
    tunnel_up,
)


APP_ID = "io.zeno.wggui"


class WgGuiWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application):
        super().__init__(application=app, default_width=900, default_height=600)
        self.set_title("wg-gui")

        self._selected_tunnel: str | None = None
        self._build_ui()
        self._refresh_tunnel_list()

    # ── UI scaffolding ─────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        toolbar = Adw.ToolbarView()
        self.set_content(toolbar)

        header = Adw.HeaderBar()
        toolbar.add_top_bar(header)

        new_btn = Gtk.Button.new_from_icon_name("list-add-symbolic")
        new_btn.set_tooltip_text("New tunnel")
        new_btn.connect("clicked", lambda *_: self._open_new_tunnel())
        header.pack_start(new_btn)

        about_btn = Gtk.Button.new_from_icon_name("help-about-symbolic")
        about_btn.connect("clicked", lambda *_: self._show_about())
        header.pack_end(about_btn)

        # Split view: sidebar (tunnels) | main (peers)
        split = Adw.NavigationSplitView()
        toolbar.set_content(split)

        # Sidebar
        sidebar_page = Adw.NavigationPage(title="Tunnels")
        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.tunnel_listbox = Gtk.ListBox()
        self.tunnel_listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.tunnel_listbox.add_css_class("navigation-sidebar")
        self.tunnel_listbox.connect("row-selected", self._on_tunnel_selected)

        scroller = Gtk.ScrolledWindow()
        scroller.set_child(self.tunnel_listbox)
        scroller.set_vexpand(True)
        sidebar_box.append(scroller)
        sidebar_page.set_child(sidebar_box)
        split.set_sidebar(sidebar_page)

        # Main content — placeholder shown until something is selected
        self.content_stack = Gtk.Stack()
        self.content_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        empty = Adw.StatusPage(
            icon_name="network-vpn-symbolic",
            title="No tunnel selected",
            description="Select a tunnel from the sidebar or create a new one.",
        )
        self.content_stack.add_named(empty, "empty")

        main_page = Adw.NavigationPage(title="Peers")
        main_page.set_child(self.content_stack)
        split.set_content(main_page)

    # ── tunnel list ────────────────────────────────────────────────────────
    def _refresh_tunnel_list(self) -> None:
        # Drop everything
        child = self.tunnel_listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.tunnel_listbox.remove(child)
            child = nxt

        try:
            tunnels = list_tunnels()
        except (WireGuardError, PermissionError, RuntimeError) as e:
            self._toast(str(e))
            tunnels = []

        if not tunnels:
            placeholder = Gtk.Label(label="No tunnels yet")
            placeholder.add_css_class("dim-label")
            placeholder.set_margin_top(12)
            self.tunnel_listbox.append(placeholder)
            return

        for t in tunnels:
            row = Gtk.ListBoxRow()
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            box.set_margin_top(6)
            box.set_margin_bottom(6)
            box.set_margin_start(12)
            box.set_margin_end(12)

            dot = Gtk.Image.new_from_icon_name(
                "network-transmit-receive-symbolic" if t.active else "network-offline-symbolic"
            )
            if t.active:
                dot.add_css_class("success")
            else:
                dot.add_css_class("dim-label")
            box.append(dot)

            label = Gtk.Label(label=t.name, xalign=0)
            label.set_hexpand(True)
            box.append(label)

            row.set_child(box)
            row.tunnel_name = t.name  # type: ignore[attr-defined]
            self.tunnel_listbox.append(row)

    def _on_tunnel_selected(self, _box, row) -> None:
        if row is None:
            return
        name = getattr(row, "tunnel_name", None)
        if not name:
            return
        self._selected_tunnel = name
        self._show_tunnel(name)

    # ── tunnel detail ──────────────────────────────────────────────────────
    def _show_tunnel(self, name: str) -> None:
        # Remove any previous detail page
        existing = self.content_stack.get_child_by_name("detail")
        if existing is not None:
            self.content_stack.remove(existing)

        detail = self._build_tunnel_detail(name)
        self.content_stack.add_named(detail, "detail")
        self.content_stack.set_visible_child_name("detail")

    def _build_tunnel_detail(self, name: str) -> Gtk.Widget:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        outer.set_margin_top(18)
        outer.set_margin_bottom(18)
        outer.set_margin_start(18)
        outer.set_margin_end(18)

        # Header: title + on/off switch + delete
        head_box = Gtk.Box(spacing=12)
        title = Gtk.Label(label=name, xalign=0)
        title.add_css_class("title-1")
        title.set_hexpand(True)
        head_box.append(title)

        is_active = name in {t.name for t in list_tunnels() if t.active}

        toggle = Gtk.Switch()
        toggle.set_active(is_active)
        toggle.connect("state-set", self._on_toggle_tunnel, name)
        head_box.append(Gtk.Label(label="Active"))
        head_box.append(toggle)

        del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
        del_btn.add_css_class("destructive-action")
        del_btn.set_tooltip_text("Delete tunnel")
        del_btn.connect("clicked", lambda *_: self._confirm_delete_tunnel(name))
        head_box.append(del_btn)

        outer.append(head_box)

        # Interface info card
        try:
            cfg = get_tunnel_config(name)
        except (WireGuardError, PermissionError) as e:
            outer.append(Gtk.Label(label=f"Failed to load config: {e}"))
            return outer

        info = Adw.PreferencesGroup(title="Interface")
        for key in ("Address", "ListenPort", "DNS"):
            val = cfg["interface"].get(key)
            if not val:
                continue
            row = Adw.ActionRow(title=key, subtitle=val)
            info.add(row)
        outer.append(info)

        # Peers
        peers_group = Adw.PreferencesGroup(title=f"Peers ({len(cfg['peers'])})")
        add_btn = Gtk.Button(label="Add peer")
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", lambda *_: self._open_add_peer(name))
        peers_group.set_header_suffix(add_btn)

        live_by_pub = {p.public_key: p for p in tunnel_status(name)} if is_active else {}

        for peer in cfg["peers"]:
            pub = peer["keys"].get("PublicKey", "")
            label = peer["label"] or (pub[:14] + "…" if pub else "(unnamed)")
            live = live_by_pub.get(pub)

            subtitle_parts = [peer["keys"].get("AllowedIPs", "")]
            if live and live.latest_handshake and live.latest_handshake != "0":
                subtitle_parts.append("connected")
            elif is_active:
                subtitle_parts.append("idle")
            row = Adw.ActionRow(title=label, subtitle=" · ".join(subtitle_parts))

            rm = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            rm.add_css_class("flat")
            rm.set_valign(Gtk.Align.CENTER)
            rm.connect("clicked", self._on_remove_peer, name, pub)
            row.add_suffix(rm)

            peers_group.add(row)

        outer.append(peers_group)

        scroller = Gtk.ScrolledWindow()
        scroller.set_child(outer)
        scroller.set_vexpand(True)
        return scroller

    # ── actions ────────────────────────────────────────────────────────────
    def _on_toggle_tunnel(self, switch, state, name) -> bool:
        try:
            if state:
                tunnel_up(name)
                self._toast(f"{name} is up")
            else:
                tunnel_down(name)
                self._toast(f"{name} is down")
        except (WireGuardError, PermissionError, RuntimeError) as e:
            self._toast(str(e))
            GLib.idle_add(lambda: switch.set_active(not state))
            return True
        GLib.idle_add(self._refresh_tunnel_list)
        GLib.idle_add(lambda: self._show_tunnel(name))
        return False

    def _on_remove_peer(self, _btn, name, pubkey) -> None:
        dialog = Adw.MessageDialog.new(self, "Remove peer?", "This action cannot be undone.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(d, response):
            if response == "remove":
                try:
                    remove_peer(name, pubkey)
                    self._toast("Peer removed")
                    self._show_tunnel(name)
                except (WireGuardError, PermissionError, RuntimeError) as e:
                    self._toast(str(e))

        dialog.connect("response", on_response)
        dialog.present()

    def _confirm_delete_tunnel(self, name) -> None:
        dialog = Adw.MessageDialog.new(self, f"Delete tunnel '{name}'?", "The tunnel will be brought down and its config deleted.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_response(d, response):
            if response == "delete":
                try:
                    delete_tunnel(name)
                    self._toast(f"Tunnel {name} deleted")
                    self._selected_tunnel = None
                    self.content_stack.set_visible_child_name("empty")
                    self._refresh_tunnel_list()
                except (WireGuardError, PermissionError, RuntimeError) as e:
                    self._toast(str(e))

        dialog.connect("response", on_response)
        dialog.present()

    def _open_new_tunnel(self) -> None:
        dialog = Adw.MessageDialog.new(self, "New tunnel", "")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("create", "Create")
        dialog.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        name_e = Gtk.Entry(placeholder_text="Name (e.g. wg0)")
        addr_e = Gtk.Entry(placeholder_text="Address (e.g. 10.10.0.1/24)")
        port_e = Gtk.Entry(placeholder_text="Listen port (default 51820)")
        dns_e = Gtk.Entry(placeholder_text="DNS (optional)")
        for w in (name_e, addr_e, port_e, dns_e):
            body.append(w)
        dialog.set_extra_child(body)

        def on_response(d, response):
            if response != "create":
                return
            try:
                port = int(port_e.get_text() or "51820")
                create_tunnel(
                    name_e.get_text().strip(),
                    address=addr_e.get_text().strip(),
                    listen_port=port,
                    dns=dns_e.get_text().strip() or None,
                )
                self._toast("Tunnel created")
                self._refresh_tunnel_list()
            except (WireGuardError, ValueError, PermissionError, RuntimeError) as e:
                self._toast(str(e))

        dialog.connect("response", on_response)
        dialog.present()

    def _open_add_peer(self, tunnel_name) -> None:
        dialog = Adw.MessageDialog.new(self, f"Add peer to {tunnel_name}", "")
        dialog.set_default_size(520, 0)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("create", "Create")
        dialog.set_response_appearance("create", Adw.ResponseAppearance.SUGGESTED)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        label_e = Gtk.Entry(placeholder_text="Label (e.g. alice-laptop)")
        allowed_e = Gtk.Entry(placeholder_text="AllowedIPs server-side (e.g. 10.10.0.2/32)")
        client_addr_e = Gtk.Entry(placeholder_text="Client address (e.g. 10.10.0.2/24)")
        endpoint_e = Gtk.Entry(placeholder_text="Server endpoint (e.g. vpn.example.com:51820)")
        dns_e = Gtk.Entry(placeholder_text="Client DNS (optional)")
        ka_e = Gtk.Entry(placeholder_text="PersistentKeepalive (default 25)")
        for w in (label_e, allowed_e, client_addr_e, endpoint_e, dns_e, ka_e):
            body.append(w)
        dialog.set_extra_child(body)

        def on_response(d, response):
            if response != "create":
                return
            try:
                ka_raw = ka_e.get_text().strip()
                ka = int(ka_raw) if ka_raw else 25
                res = add_peer(
                    tunnel_name,
                    label_e.get_text().strip(),
                    allowed_e.get_text().strip(),
                    persistent_keepalive=ka,
                )
                server_pub = get_server_pubkey(tunnel_name)
                client_cfg = peer_config_for_qr(
                    private_key=res["private_key"],
                    address=client_addr_e.get_text().strip(),
                    dns=dns_e.get_text().strip() or None,
                    server_public_key=server_pub,
                    server_endpoint=endpoint_e.get_text().strip(),
                    preshared_key=res.get("preshared_key"),
                    persistent_keepalive=ka,
                )
                self._show_qr(client_cfg)
                self._show_tunnel(tunnel_name)
            except (WireGuardError, PermissionError, RuntimeError) as e:
                self._toast(str(e))

        dialog.connect("response", on_response)
        dialog.present()

    def _show_qr(self, client_cfg: str) -> None:
        from wg_gui.core.qr import png_bytes

        png = png_bytes(client_cfg)

        loader = Gio.MemoryInputStream.new_from_data(png, None)
        from gi.repository import GdkPixbuf
        pixbuf = GdkPixbuf.Pixbuf.new_from_stream(loader, None)

        dialog = Adw.MessageDialog.new(
            self,
            "Peer created — scan or save now",
            "wg-gui does not store private keys. This is your only chance.",
        )
        dialog.add_response("close", "Close")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        img = Gtk.Picture.new_for_pixbuf(pixbuf)
        img.set_size_request(280, 280)
        box.append(img)
        textview = Gtk.TextView()
        textview.get_buffer().set_text(client_cfg)
        textview.set_editable(False)
        textview.set_monospace(True)
        sc = Gtk.ScrolledWindow()
        sc.set_child(textview)
        sc.set_min_content_height(120)
        box.append(sc)
        dialog.set_extra_child(box)
        dialog.present()

    def _show_about(self) -> None:
        about = Adw.AboutWindow(
            transient_for=self,
            application_name="wg-gui",
            application_icon="network-vpn-symbolic",
            version=__version__,
            developer_name="ZenoCloud",
            license_type=Gtk.License.MIT_X11,
            comments="GTK and web GUI for WireGuard.",
        )
        about.present()

    def _toast(self, text: str) -> None:
        # Stderr fallback if not running under Adw.ToastOverlay (MVP)
        import sys
        print(text, file=sys.stderr)


class WgGuiApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self):
        win = WgGuiWindow(self)
        win.present()
