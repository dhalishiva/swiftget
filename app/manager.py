#!/usr/bin/python3
import os
import signal
import sys
from urllib.parse import urlsplit

import bridge
import engine
import destinations
import video
import removal
import relink
from bridge import ROOT, DATA


def size(n):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if n < 1024 or unit == 'TB':
            return ('%.0f' if unit == 'B' or n >= 100 else '%.1f') % n + ' ' + unit
        n /= 1024.0


def remaining(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return str(seconds) + 's left'
    if seconds < 3600:
        return '{}m {}s left'.format(seconds//60, seconds % 60)
    return '{}h {}m left'.format(seconds//3600, seconds//60 % 60)


def kind(name):
    return destinations.classify(name)[1]


def init_gtk():
    global Gtk, GLib, Gdk, Pango, art
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('Gdk', '3.0')
    from gi.repository import Gtk, GLib, Gdk, Pango
    import art
    GLib.set_application_name('SwiftGet')
    GLib.set_prgname('swiftget')
    css = Gtk.CssProvider()
    with open(os.path.join(ROOT, 'style.css'), 'rb') as f:
        # GTK 3.18 predates CSS nodes and min-height.
        data = f.read()
        if Gtk.get_minor_version() < 20:
            data = data.split(b'.track trough')[0].replace(b':disabled', b':insensitive')
            data += b'.track.trough { background-color: #eaedfa; } .track.progressbar { background-image: none; background-color: #5557e7; }'
            for pixels in (11, 12, 13, 14, 22, 23):
                data = data.replace(('font-size: %dpx' % pixels).encode(),
                                    ('font-size: %dpx' % round(pixels * .8)).encode())
        css.load_from_data(data)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 600)


def style(w, classes):
    for name in classes.split():
        w.get_style_context().add_class(name)
    return w


def box(vertical=False, gap=0, css=''):
    widget = style(Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else
                           Gtk.Orientation.HORIZONTAL, spacing=gap), css)
    if Gtk.get_minor_version() < 20:
        # Older GTK ignores CSS padding on boxes.
        padding = {'bar': 15, 'heading': 17, 'sidebar': 11, 'item': 15, 'bottom': 12}
        widget.set_border_width(padding.get(css, 0))
    return widget


def add(parent, widget, expand=False):
    parent.pack_start(widget, expand, True, 0)
    return widget


def label(text='', css='', trim=False):
    w = style(Gtk.Label(label=text, xalign=0), css)
    if trim:
        w.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        w.set_width_chars(2)
    return w


def button(key, text, callback, css='', tip=''):
    w = style(Gtk.Button(), 'control ' + css)
    row = box(gap=8)
    w.add(row)
    row.set_halign(Gtk.Align.CENTER)
    if key:
        add(row, art.icon(key, 18, '#ffffff' if 'primary' in css else '#55617e'))
    if text:
        add(row, label(text))
    if tip:
        w.set_tooltip_text(tip)
        w.get_accessible().set_name(tip)
    w.connect('clicked', lambda unused: callback())
    w.set_valign(Gtk.Align.CENTER)
    return w


def browse(folder):
    os.makedirs(folder, exist_ok=True)
    Gtk.show_uri(Gdk.Screen.get_default(), GLib.filename_to_uri(folder, None),
                 Gtk.get_current_event_time())


ACTIVE = ('Queued', 'Connecting', 'Downloading', 'Retrying', 'Pausing')
FILTERS = [('All downloads', 'all'), ('In progress', 'down'), ('Paused', 'pause'),
           ('Finished', 'done'), ('Failed', 'error'), ('Video', 'video'),
           ('Audio', 'music'), ('Compressed', 'archive'), ('Images', 'image'), ('Other files', 'file')]


class Row:
    def __init__(self, ui, job):
        self.ui, self.job = ui, job
        self.widget = Gtk.EventBox()
        self.widget.set_visible_window(False)
        self.widget.set_can_focus(True)
        self.widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.widget.connect('button-press-event', self.pressed)
        self.widget.connect('key-press-event', self.key)
        self.widget.connect('popup-menu', lambda _: self.popup())
        self.body = box(gap=15, css='item')
        self.widget.add(self.body)
        self.icon = add(self.body, Gtk.Image())
        content = add(self.body, box(True, 7), True)
        self.name = add(content, label('', 'bold', True))
        self.track = add(content, style(Gtk.ProgressBar(), 'track'))
        self.track.set_no_show_all(True)
        self.detail = add(content, label('', 'small', True))
        self.actions = add(self.body, box(gap=3))
        self.last = None
        self.widget.show_all()
        self.update()

    def select(self):
        previous = self.ui.rows.get(self.ui.selected_id)
        if previous is not None:
            previous.body.get_style_context().remove_class('chosen')
        self.ui.selected_id = self.job['id']
        self.body.get_style_context().add_class('chosen')
        self.widget.grab_focus()

    def pressed(self, widget, event):
        if event.button not in (1, 3):
            return False
        self.select()
        if event.button == 3:
            self.popup(event)
        elif event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self.ui.properties(self.job)
        return True

    def key(self, widget, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.select()
            self.ui.properties(self.job)
            return True
        return False

    def popup(self, event=None):
        self.select()
        menu = self.menu = Gtk.Menu()
        def entry(title, callback):
            item = Gtk.MenuItem.new_with_label(title)
            item.connect('activate', lambda _: callback())
            menu.append(item)
        entry('Properties', lambda: self.ui.properties(self.job))
        entry('Copy download link', lambda: Gtk.Clipboard.get(
            Gdk.SELECTION_CLIPBOARD).set_text(self.job['url'], -1))
        entry('Open containing folder', lambda: self.ui.folder(self.job['folder']))
        menu.show_all()
        if Gtk.get_minor_version() >= 22:
            if event:
                menu.popup_at_pointer(event)
            else:
                menu.popup_at_widget(self.widget, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST, None)
        else:
            menu.popup(None, None, None, None, event.button if event else 0,
                       event.time if event else Gtk.get_current_event_time())
        return True

    def update(self):
        job = self.job
        state, total, done = job['state'], job['total'], job['done']
        signature = state, job['name']
        if self.last != signature:
            self.last = signature
            self.icon.set_from_pixbuf(art.icon('video' if job.get('video') else kind(job['name']), 42, tile=True).get_pixbuf())
            self.name.set_text(job['name'])
            self.name.set_tooltip_text(os.path.join(job['folder'], job['name']))
            for child in self.actions.get_children():
                child.destroy()
            def action(key, tip, callback):
                add(self.actions, button(key, '', callback, 'compact', tip))
            if state == 'Finished':
                action('folder', 'Open containing folder', lambda: self.ui.folder(job['folder']))
            elif state in ('Paused', 'Failed'):
                tip = 'Retry resume or restart…' if job.get('restart_required') else (
                    'Retry' if state == 'Failed' else 'Resume')
                action('play', tip, lambda: self.ui.resume(job))
            elif state != 'Pausing':
                action('pause', 'Pause', lambda: self.ui.pause(job))
            action('copy', 'Copy download link', lambda: Gtk.Clipboard.get(
                Gdk.SELECTION_CLIPBOARD).set_text(job['url'], -1))
            if state not in ACTIVE or state == 'Queued':
                action('remove', 'Remove from list or move file to Trash' if state == 'Finished'
                       else 'Remove unfinished download', lambda: self.ui.remove(job))
            self.actions.show_all()
            self.track.set_visible(state not in ('Finished', 'Queued', 'Failed'))
            for css, enabled in [('success', state == 'Finished'), ('danger', state == 'Failed'),
                                 ('focus', state == 'Downloading')]:
                ctx = self.detail.get_style_context()
                (ctx.add_class if enabled else ctx.remove_class)(css)
            ctx = self.track.get_style_context()
            (ctx.add_class if state == 'Paused' else ctx.remove_class)('stopped')
        fields = [state]
        if total:
            self.track.set_fraction(min(1, done / total))
            if state != 'Finished':
                fields = ['{:.0%}'.format(done/total) if state == 'Downloading' else state,
                          size(done) + ' of ' + size(total)]
            else:
                fields.append(size(done))
        elif state == 'Downloading':
            self.track.pulse()
            fields.append(size(done))
        elif done and state in ('Paused', 'Pausing', 'Connecting', 'Queued', 'Failed'):
            fields.append(size(done) + ' saved')
        else:
            self.track.set_fraction(0)
        if state == 'Failed':
            if job.get('restart_required'):
                fields[0] = 'Cannot resume'
            fields.append(job['error'])
        elif state == 'Paused' and job['id'] in self.ui.held:
            fields.append('Connection held · Keep SwiftGet open')
        elif state == 'Paused' and not job['resumable'] and done:
            fields.append('Resume depends on server support')
        elif job.get('speed') and state == 'Downloading':
            fields.append(size(job['speed']) + '/s')
            if total:
                fields.append(remaining((total-done)/job['speed']))
        else:
            fields.append(urlsplit(job['url']).hostname)
        text = '   ·   '.join(fields)
        self.detail.set_text(text)
        self.detail.set_tooltip_text(text)


class Properties:
    def __init__(self, ui, job):
        self.ui, self.job = ui, job
        self.check = None
        self.closed = False
        editable = relink.editable(job)
        d = self.dialog = style(Gtk.Dialog(title='Download properties', transient_for=ui.w,
                                          modal=True), 'surface')
        d.set_default_size(568, -1)
        d.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        d.set_destroy_with_parent(True)
        panel = d.get_content_area()
        panel.set_border_width(22)
        panel.set_spacing(15)
        head = add(panel, box(gap=13))
        add(head, art.icon('video' if job.get('video') else kind(job['name']), 44, tile=True))
        summary = add(head, box(True, 4), True)
        name = add(summary, label(job['name'], 'bold', True))
        name.set_tooltip_text(job['name'])
        progress = size(job['done'])
        if job['total']:
            progress += ' of ' + size(job['total']) + '   ·   {:.1%}'.format(job['done']/job['total'])
        add(summary, label(job['state'] + '   ·   ' + progress, 'sub'))
        if job['total']:
            track = add(panel, style(Gtk.ProgressBar(), 'track'))
            track.set_fraction(min(1, job['done']/job['total']))
        location = add(panel, box(gap=10))
        add(location, art.icon('folder'))
        path = add(location, label(job['folder'], 'sub', True), True)
        path.set_tooltip_text(job['folder'])
        path.set_selectable(True)
        line = add(panel, box(True, 7))
        add(line, label('Download link', 'bold'))
        self.link = add(line, style(Gtk.Entry(), 'review-entry'))
        self.link.set_text(job['url'])
        self.link.set_position(0)
        self.link.set_editable(editable)
        self.link.set_placeholder_text('Paste a fresh HTTP or HTTPS link')
        if editable:
            hint = 'Paste a fresh direct link to the same file. SwiftGet will check it before replacing the old link.'
            if job['id'] in ui.held:
                hint += ' Saving a new link closes the held connection.'
        elif job['state'] == 'Finished':
            hint = 'This download is complete.'
        elif job.get('video'):
            hint = 'Video page downloads use the video helper. Link replacement is available for direct files.'
        else:
            hint = 'Pause the download and reopen Properties to change its link.'
        self.hint = add(line, label(hint, 'sub'))
        self.hint.set_line_wrap(True)
        self.hint.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.hint.set_max_width_chars(65)
        self.message = add(panel, label('', 'focus'))
        self.message.set_no_show_all(True)
        self.message.set_line_wrap(True)
        self.message.set_max_width_chars(65)
        self.message.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        foot = add(panel, box(gap=9))
        add(foot, box(), True)
        add(foot, button('', 'Cancel' if editable else 'Close', self.close, 'outlined'))
        if editable:
            self.save = add(foot, button('', 'Save', lambda: self.submit(False), 'outlined'))
            self.resume = add(foot, button('play', 'Save & resume', lambda: self.submit(True), 'primary'))
        d.connect('response', lambda *_: self.close())
        d.connect('destroy', self.destroyed)
        d.show_all()
        self.link.grab_focus()
        if editable:
            self.link.select_region(0, -1)
        d.present()

    def destroyed(self, *unused):
        self.closed = True
        if self.check:
            self.check.stop.set()
        self.ui.details = None

    def close(self):
        self.dialog.destroy()

    def submit(self, resume):
        if self.check or self.closed:
            return
        try:
            url = engine.normalize(self.link.get_text())
            if url == self.job['url']:
                self.close()
                if resume:
                    self.ui.resume(self.job)
                return
            check = relink.LinkCheck(self.job, DATA, url)
            check.start()
        except Exception as exc:
            self.show_error(str(exc))
            return
        self.check = check
        self.message.get_style_context().remove_class('danger')
        self.message.set_text(check.message)
        self.message.show()
        for field in (self.save, self.resume, self.link):
            field.set_sensitive(False)
        GLib.timeout_add(100, self.poll, resume)

    def show_error(self, text):
        self.message.get_style_context().add_class('danger')
        self.message.set_text(text)
        self.message.show()
        for field in (self.save, self.resume, self.link):
            field.set_sensitive(True)
        self.link.grab_focus()

    def poll(self, resume):
        if self.closed or self.ui.closing:
            if self.check:
                self.check.stop.set()
            return False
        if self.check.is_alive():
            self.message.set_text(self.check.message)
            return True
        check, self.check = self.check, None
        if check.error:
            self.show_error(check.error)
            return False
        try:
            relink.apply(self.job, check, resume, self.ui.save)
        except Exception as exc:
            self.show_error(str(exc))
            return False
        # Retire the old socket only after the verified job has been saved.
        old = self.ui.held.pop(self.job['id'], None)
        if old:
            old.stop.set()
            old.join()
        self.close()
        self.ui.refresh()
        row = self.ui.rows.get(self.job['id'])
        if row:
            row.update()
        return False


class Review:
    """Keep the socket responsive while showing one confirmation at a time."""
    def __init__(self, ui):
        self.ui = ui
        self.item = ui.pending[0]
        self.root = ui.config['folder']
        self.auto_path = self.auto_name = True
        self.updating = False
        d = self.dialog = style(Gtk.Dialog(title='SwiftGet', transient_for=ui.w, modal=True), 'surface')
        d.set_default_size(560, -1)
        d.set_position(Gtk.WindowPosition.CENTER_ON_PARENT)
        d.set_destroy_with_parent(True)
        panel = d.get_content_area()
        panel.set_border_width(22)
        panel.set_spacing(13)

        head = add(panel, box(gap=13))
        self.icon = add(head, Gtk.Image())
        heading = add(head, box(True, 3), True)
        add(heading, label('Confirm download', 'title'))
        self.category = add(heading, label('', 'sub'))
        self.waiting = add(head, label('', 'small'))

        line = add(panel, box(True, 6))
        add(line, label('Download link', 'bold'))
        self.url = add(line, style(Gtk.Entry(), 'review-entry'))
        self.url.set_text(self.item['url'])
        self.url.set_position(0)
        self.url.set_tooltip_text('Edit the HTTP or HTTPS link')

        line = add(panel, box(True, 6))
        add(line, label('File name', 'bold'))
        self.name = add(line, style(Gtk.Entry(), 'review-entry'))
        self.name.set_text(destinations.suggest(self.item, self.item['url'])[0])

        line = add(panel, box(True, 5))
        top = add(line, box(gap=10))
        add(top, label('Save to', 'bold'), True)
        self.reset = add(top, button('', 'Use suggested folder', self.reset_path, 'compact'))
        row = add(line, box(gap=8))
        self.path = add(row, style(Gtk.Entry(), 'review-entry'), True)
        add(row, button('folder', 'Browse', self.browse, 'outlined'))
        self.note = add(panel, label('', 'small', True))
        self.error = add(panel, label('', 'danger'))
        self.error.set_no_show_all(True)
        self.error.set_line_wrap(True)
        self.error.set_max_width_chars(58)
        self.error.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        foot = add(panel, box(gap=10))
        add(foot, box(), True)
        add(foot, button('', 'Cancel', lambda: d.response(Gtk.ResponseType.CANCEL), 'outlined'))
        self.start = add(foot, button('down', 'Start download',
                                      lambda: d.response(Gtk.ResponseType.OK), 'primary'))
        self.name.connect('changed', self.name_changed)
        self.url.connect('changed', self.url_changed)
        self.path.connect('changed', self.path_changed)
        d.connect('response', self.respond)
        d.connect('delete-event', self.cancel)
        d.show_all()
        self.error.hide()
        self.update()
        self.count()
        self.name.grab_focus()
        self.name.select_region(0, len(os.path.splitext(self.name.get_text())[0]))
        d.present()

    def cancel(self, dialog, event):
        if self.ui.review is self:
            dialog.response(Gtk.ResponseType.CANCEL)
        return True

    def count(self):
        n = len(self.ui.pending) - 1
        self.waiting.set_text('{} more waiting'.format(n) if n else '')

    def browse(self):
        chooser = Gtk.FileChooserDialog(title='Choose destination folder',
                                        transient_for=self.dialog, modal=True,
                                        action=Gtk.FileChooserAction.SELECT_FOLDER)
        chooser.add_button('Cancel', Gtk.ResponseType.CANCEL)
        chooser.add_button('Select folder', Gtk.ResponseType.OK)
        current = os.path.expanduser(self.path.get_text())
        chooser.set_current_folder(current if os.path.isdir(current) else self.root)
        if chooser.run() == Gtk.ResponseType.OK and chooser.get_filename():
            self.path.set_text(chooser.get_filename())
        chooser.destroy()

    def reset_path(self):
        self.auto_path = True
        self.update()

    def path_changed(self, field):
        if not self.updating:
            self.auto_path = False
            self.reset.set_sensitive(True)
            self.error.hide()
        self.path.set_tooltip_text(field.get_text())

    def name_changed(self, field):
        if not self.updating:
            self.auto_name = False
            self.update()

    def url_changed(self, field):
        if self.auto_name:
            try:
                name, _ = destinations.suggest(self.item, field.get_text())
            except ValueError:
                return
            self.updating = True
            self.name.set_text(name)
            self.updating = False
        self.update()

    def update(self):
        self.error.hide()
        url, name = self.url.get_text(), self.name.get_text()
        category = destinations.category(self.item, url, name)
        try:
            stream = destinations.suggest(self.item, url)[1]
        except ValueError:
            stream = False
        icon = 'video' if category == 'Video' else kind(name)
        self.icon.set_from_pixbuf(art.icon(icon, 44, tile=True).get_pixbuf())
        if category == destinations.TEMP:
            description = 'Unknown file type'
        else:
            description = category
        if stream:
            description += '   ·   The stream determines the file extension.'
        self.category.set_text(description)
        self.updating = True
        if self.auto_path:
            self.path.set_text(os.path.join(self.root, category))
            self.path.set_position(-1)
        self.reset.set_sensitive(not self.auto_path)
        self.updating = False
        temp = os.path.join(self.root, destinations.TEMP)
        text = ('Unknown types stay in ' if category == destinations.TEMP and self.auto_path
                else 'While downloading, files are stored in ') + temp
        self.note.set_text(text)
        self.note.set_tooltip_text(text)

    def respond(self, dialog, response):
        if self.ui.review is not self:
            return
        try:
            job = None
            if response == Gtk.ResponseType.OK:
                job = destinations.confirm(self.item, self.root, self.url.get_text(),
                                           self.name.get_text(), self.path.get_text())
            self.ui.finish_review(job)
        except (ValueError, OSError) as exc:
            self.error.set_text(str(exc))
            self.error.show()
            return
        self.ui.review = None
        dialog.destroy()
        GLib.idle_add(self.ui.next_review)


class Manager:
    def __init__(self, server):
        self.server = server
        self.path = os.path.join(DATA, 'queue.json')
        default = (GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
                   or os.path.expanduser('~/Downloads'))
        self.config = engine.load(self.path, dict(folder=default, parallel=3, jobs=[]))
        # Apply the upgrade once. A later choice of a lower limit must stick.
        if self.config.get('connection_limit') != engine.MAX_CONNECTIONS:
            self.config.update(connection_limit=engine.MAX_CONNECTIONS,
                               connections=engine.MAX_CONNECTIONS)
        if self.config.get('layout') != 2:
            # New transfers use a managed tree. Existing job paths stay intact.
            self.config.update(layout=2, folder=os.path.join(default, 'SwiftGet'))
        self.pending = self.config.setdefault('pending', [])
        self.review = None
        self.jobs = self.config['jobs']
        for j in self.jobs:
            if j['state'] in ACTIVE:
                j['state'] = 'Paused'
            j['speed'] = 0
        self.work, self.rows, self.filters = {}, {}, []
        self.held = {}
        self.details = None
        self.selected_id = None
        self.current, self.closing = 0, False
        w = self.w = style(Gtk.Window(title='SwiftGet'), 'surface')
        w.set_icon_from_file(os.path.join(ROOT, 'logo.svg'))
        w.set_default_size(982, 655)
        w.set_position(Gtk.WindowPosition.CENTER)
        w.connect('delete-event', self.close)
        w.connect('key-press-event', self.key)
        w.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        w.drag_dest_add_uri_targets()
        w.drag_dest_add_text_targets()
        w.connect('drag-data-received', self.drop)
        base = box(True)
        w.add(base)
        bar = add(base, box(gap=10, css='bar'))
        from gi.repository import GdkPixbuf
        logo = GdkPixbuf.Pixbuf.new_from_file_at_scale(os.path.join(ROOT, 'logo.svg'), 36, 36, True)
        add(bar, Gtk.Image.new_from_pixbuf(logo))
        add(bar, label('SwiftGet', 'brand'))
        add(bar, box(), True)
        self.search = add(bar, style(Gtk.SearchEntry(), 'search'))
        self.search.set_width_chars(19)
        self.search.set_placeholder_text('Search downloads')
        self.search.connect('search-changed', lambda *_: self.refresh())
        add(bar, button('folder', '', self.folder, 'compact', 'Open downloads folder'))
        add(bar, button('settings', '', self.settings, 'compact', 'Preferences'))
        add(bar, button('add', 'Add links', self.prompt, 'primary', 'Add links (Ctrl+N)'))
        body = add(base, box(), True)
        rail = add(body, Gtk.ScrolledWindow())
        rail.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        rail.set_min_content_width(206)
        side = box(True, 3, 'sidebar')
        side.set_size_request(206, -1)
        rail.add(side)
        for i, (title, key) in enumerate(FILTERS):
            if i in (0, 5):
                h = add(side, label('LIBRARY' if not i else 'FILE TYPES', 'caption'))
                h.set_margin_top(11 if i else 0)
            item = style(Gtk.Button(), 'control nav')
            row = box(gap=10)
            item.add(row)
            add(row, art.icon(key, 17))
            add(row, label(title), True)
            count = add(row, label('', 'count'))
            item.connect('clicked', lambda _, n=i: self.select(n))
            add(side, item)
            self.filters.append((item, count))
        main = add(body, box(True, css='sheet'), True)
        heading = add(main, box(gap=8, css='heading'))
        self.title = add(heading, label('', 'title'), True)
        self.bulk = add(heading, box(gap=6))
        self.pause_all = add(self.bulk, button('pause', 'Pause all', self.pause_all_jobs, 'outlined'))
        self.resume_all = add(self.bulk, button('play', 'Resume all', self.resume_jobs, 'outlined'))
        self.clear = add(self.bulk, button('', 'Clear history', self.clear_finished, 'outlined', 'Remove finished entries and keep files on disk'))
        self.stack = add(main, Gtk.Stack(), True)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.list = box(True, css='sheet')
        self.scroll.add(self.list)
        self.stack.add_named(self.scroll, 'list')
        empty = box(True, 11)
        empty.set_valign(Gtk.Align.CENTER)
        empty.set_halign(Gtk.Align.CENTER)
        empty.set_margin_bottom(56)
        add(empty, art.illustration())
        self.empty_title = add(empty, label('', 'title'))
        self.empty_hint = add(empty, label('', 'sub'))
        for item in (self.empty_title, self.empty_hint):
            item.set_halign(Gtk.Align.CENTER)
        self.stack.add_named(empty, 'empty')
        footer = add(base, box(gap=9, css='bottom'))
        add(footer, art.icon('speed', 17, '#4e54de'))
        self.speed = add(footer, label('', 'focus'))
        self.summary = add(footer, label('', 'sub'), True)
        self.destination = add(footer, label('', 'small', True), True)
        self.destination.set_xalign(1)
        w.show_all()
        self.select(0)
        try:
            destinations.setup(self.config['folder'])
        except OSError as exc:
            self.notice('Could not prepare download folders', str(exc))
        GLib.timeout_add(250, self.tick)
        GLib.io_add_watch(server.fileno(), GLib.PRIORITY_DEFAULT, GLib.IO_IN, self.handle)

    def key(self, w, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK:
            func = {Gdk.KEY_n: self.prompt, Gdk.KEY_f: self.search.grab_focus,
                    Gdk.KEY_q: self.w.close}.get(event.keyval)
            if func:
                func()
                return True
        return False

    def drop(self, w, context, x, y, data, info, stamp):
        text = '\n'.join(data.get_uris() or []) or data.get_text()
        if text:
            self.prompt(text)
        Gtk.drag_finish(context, bool(text), False, stamp)

    def save(self):
        engine.save(self.path, self.config)

    def notice(self, title, detail, ask=False):
        dialog = Gtk.MessageDialog(transient_for=self.w, modal=True,
                                  message_type=Gtk.MessageType.QUESTION if ask else Gtk.MessageType.ERROR,
                                  buttons=Gtk.ButtonsType.OK_CANCEL if ask else Gtk.ButtonsType.CLOSE,
                                  text=title)
        dialog.format_secondary_text(detail)
        result = dialog.run()
        dialog.destroy()
        return result == Gtk.ResponseType.OK

    def folder(self, path=None):
        try:
            browse(path or self.config['folder'])
        except Exception as exc:
            self.notice('Cannot open folder', str(exc))

    def request(self, message):
        if self.closing:
            raise ValueError('SwiftGet is closing.')
        if message.get('action') in ('review', 'add', 'video'):
            self.enqueue(message['urls'], message.get('video') or message['action'] == 'video',
                         message.get('filename'), message.get('player', False), message.get('title'))
        elif message.get('action') != 'open':
            raise ValueError('Unknown request.')
        active = self.details or self.review
        (active.dialog if active else self.w).present()
        return {'ok': True, 'version': '1.3.0'}

    def handle(self, *args):
        client, _ = self.server.accept()
        with client:
            client.settimeout(1)
            try:
                with client.makefile('rb') as stream:
                    reply = self.request(bridge.receive(stream))
            except Exception as exc:
                reply = {'ok': False, 'error': str(exc)}
            try:
                client.sendall(bridge.encode(reply))
            except OSError:
                pass
        return True

    def enqueue(self, urls, as_video=False, hint='', player=False, title=''):
        # Acknowledging Chrome must not wait for a user or start a transfer.
        new = [destinations.draft(url, as_video, hint, player, title)
               for url in urls if url.strip()]
        if not new:
            raise ValueError('Paste at least one download link.')
        self.pending.extend(new)
        try:
            self.save()
        except Exception:
            del self.pending[-len(new):]
            raise
        if self.review:
            self.review.count()
            self.review.dialog.present()
        else:
            GLib.idle_add(self.next_review)

    def next_review(self):
        if not self.pending or self.review or self.closing:
            return False
        if any(w.get_visible() and w.get_modal() for w in Gtk.Window.list_toplevels()):
            return False
        self.review = Review(self)
        return False

    def finish_review(self, job):
        item = self.pending.pop(0)
        if job:
            self.jobs.append(job)
        try:
            self.save()
        except Exception:
            self.pending.insert(0, item)
            if job:
                self.jobs.pop()
            raise
        if job:
            self.search.set_text('')
            self.select(0)
            self.scroll.get_vadjustment().set_value(0)

    def dialog(self, title, ok):
        d = Gtk.Dialog(title=title, transient_for=self.w, modal=True)
        d.add_button('Cancel', Gtk.ResponseType.CANCEL)
        d.add_button(ok, Gtk.ResponseType.OK).get_style_context().add_class('suggested-action')
        panel = d.get_content_area()
        panel.set_border_width(18)
        panel.set_spacing(12)
        return d, panel

    def chooser(self, panel):
        add(panel, label('SwiftGet root folder'))
        folder = add(panel, Gtk.FileChooserButton(title='Choose download folder',
                                                 action=Gtk.FileChooserAction.SELECT_FOLDER))
        folder.set_current_folder(self.config['folder'])
        folder.set_filename(self.config['folder'])
        return folder

    def prompt(self, initial=''):
        d, panel = self.dialog('Add links', 'Review downloads')
        add(panel, label('Paste one HTTP or HTTPS link per line'))
        scroll = add(panel, Gtk.ScrolledWindow(), True)
        scroll.set_size_request(475, 132)
        scroll.set_shadow_type(Gtk.ShadowType.IN)
        view = Gtk.TextView(wrap_mode=Gtk.WrapMode.CHAR)
        view.set_border_width(9)
        scroll.add(view)
        buf = view.get_buffer()
        if not initial:
            clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text() or ''
            if clip.strip().startswith(('http://', 'https://')) and len(clip) <= 16384:
                initial = clip.strip()
        buf.set_text(initial)
        add(panel, label('Review the file name and folder for each link before it starts.'))
        d.show_all()
        view.grab_focus()
        while d.run() == Gtk.ResponseType.OK:
            try:
                text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)
                self.enqueue(text.splitlines())
                break
            except Exception as exc:
                self.notice('Could not add links', str(exc))
        d.destroy()

    def settings(self):
        d, panel = self.dialog('Preferences', 'Save')
        d.set_default_size(410, -1)
        folder = self.chooser(panel)
        fields = {}
        for title, key, limit in [('Simultaneous downloads', 'parallel', 6),
                                  ('Connections per file', 'connections', engine.MAX_CONNECTIONS)]:
            row = add(panel, box(gap=20))
            add(row, label(title), True)
            fields[key] = add(row, Gtk.SpinButton.new_with_range(1, limit, 1))
            fields[key].set_value(self.config[key])
        add(panel, label('This limit applies to new and resumed downloads.'))
        add(panel, label('Small files and some servers use fewer connections.'))
        d.show_all()
        if d.run() == Gtk.ResponseType.OK:
            selected = folder.get_filename() or self.config['folder']
            try:
                destinations.setup(selected)
            except OSError as exc:
                d.destroy()
                self.notice('Cannot create download folders', str(exc))
                return
            self.config['folder'] = selected
            for key, field in fields.items():
                self.config[key] = field.get_value_as_int()
            self.save()
            self.refresh()
        d.destroy()

    def properties(self, job):
        if self.details:
            self.details.dialog.present()
        elif job in self.jobs and not self.closing:
            self.details = Properties(self, job)

    def request_pause(self, job):
        worker = self.work.get(job['id'])
        if worker:
            job['state'] = 'Pausing'
            if isinstance(worker, engine.Transfer) and not self.closing:
                worker.pause()
            else:
                worker.stop.set()
        elif job['state'] == 'Queued':
            job['state'] = 'Paused'

    def pause(self, job):
        self.request_pause(job)
        self.save()
        self.refresh()

    def resume(self, job):
        if job.get('restart_required'):
            dialog = Gtk.MessageDialog(transient_for=self.w, modal=True,
                                       message_type=Gtk.MessageType.WARNING,
                                       buttons=Gtk.ButtonsType.NONE, text='Unable to resume this file')
            dialog.format_secondary_text(job['error'] + '\n\nRetry keeps the partial file. '
                                         'Restart from zero discards the saved part of ' + job['name'] + '.')
            dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
            if relink.editable(job):
                dialog.add_button('Properties…', 3)
            dialog.add_button('Restart from zero', 1).get_style_context().add_class('destructive-action')
            dialog.add_button('Retry resume', 2)
            dialog.set_default_response(Gtk.ResponseType.CANCEL)
            choice = dialog.run()
            dialog.destroy()
            if self.closing or job not in self.jobs:
                return
            if choice == 3:
                self.properties(job)
                return
            if choice not in (1, 2):
                return
            if choice == 1:
                try:
                    engine.discard(job, DATA)
                except OSError as exc:
                    self.notice('Could not restart', str(exc))
                    return
                job.update(done=0, total=None, resumable=False)
            job['restart_required'] = False
        job.update(state='Queued', error='')
        self.save()
        self.refresh()

    def pause_all_jobs(self):
        for j in self.jobs:
            if j['state'] in ACTIVE:
                self.request_pause(j)
        self.save()
        self.refresh()

    def resume_jobs(self):
        for j in self.jobs:
            if j['state'] == 'Paused':
                j['state'] = 'Queued'
        self.save()
        self.refresh()

    def remove(self, job):
        if job['state'] == 'Finished':
            try:
                current = removal.identity(job)
                expected = current if job.get('file_identity', current) == current else None
            except (ValueError, OSError):
                expected = None
            d = Gtk.MessageDialog(transient_for=self.w, modal=True, message_type=Gtk.MessageType.QUESTION,
                                  buttons=Gtk.ButtonsType.NONE, text='Remove finished download?')
            detail = 'Remove from list keeps the file on disk.'
            if expected:
                detail += ' Move to Trash lets you restore it from your file manager.'
            else:
                detail += ' The original file was moved, modified or replaced.'
            d.format_secondary_text(job['name'] + '\n' + job['folder'] + '\n\n' + detail)
            d.add_button('Cancel', Gtk.ResponseType.CANCEL)
            if expected:
                d.add_button('Move to Trash', 1)
            d.add_button('Remove from list', 2)
            d.set_default_response(Gtk.ResponseType.CANCEL)
            response = d.run()
            d.destroy()
            if response not in (1, 2) or job not in self.jobs:
                return
            if response == 1:
                try:
                    removal.trash(job, expected)
                except Exception as exc:
                    self.notice('Could not move file to Trash', str(exc))
                    return
        else:
            # Freeze queued jobs while the nested dialog processes GTK events.
            was_queued = job['state'] == 'Queued'
            if was_queued:
                self.pause(job)
            if not self.notice('Remove unfinished download?', job['name'] +
                               '\n\nThis permanently discards any partial data. Completed files stay on disk.', True):
                if was_queued and not self.closing and job in self.jobs:
                    self.resume(job)
                return
            if job not in self.jobs or job['state'] not in ('Paused', 'Failed'):
                return
            try:
                held = self.held.pop(job['id'], None)
                if held:
                    held.stop.set()
                    held.join()
                if job.get('video'):
                    video.discard(job)
                else:
                    engine.discard(job, DATA)
            except OSError as exc:
                self.notice('Cannot remove partial data', str(exc))
                return
        self.jobs.remove(job)
        self.save()
        self.refresh()

    def clear_finished(self):
        self.jobs[:] = [j for j in self.jobs if j['state'] != 'Finished']
        self.save()
        self.refresh()

    def select(self, index):
        self.current = index
        self.title.set_text(FILTERS[index][0])
        for i, (item, count) in enumerate(self.filters):
            ctx = item.get_style_context()
            (ctx.add_class if i == index else ctx.remove_class)('selected')
        self.refresh()

    def refresh(self):
        query = self.search.get_text().strip().casefold()
        counts = [0] * len(FILTERS)
        shown = set()
        for j in self.jobs:
            state = j['state']
            group = 1 if state in ACTIVE else {'Paused': 2, 'Finished': 3, 'Failed': 4}[state]
            category = ['video', 'music', 'archive', 'image', 'file'].index('video' if j.get('video') else kind(j['name'])) + 5
            for n in (0, group, category):
                counts[n] += 1
            if self.current not in (0, group, category) or query not in j['name'].casefold():
                continue
            key = j['id']
            shown.add(key)
            if key not in self.rows:
                r = self.rows[key] = Row(self, j)
                add(self.list, r.widget)
                self.list.reorder_child(r.widget, 0)
            elif state in ACTIVE or self.rows[key].last != (state, j['name']):
                self.rows[key].update()
        for key in set(self.rows) - shown:
            self.rows.pop(key).widget.destroy()
        for n, (_, count) in enumerate(self.filters):
            count.set_text(str(counts[n]) if n < 5 or counts[n] else '')
        self.pause_all.set_visible(bool(counts[1]))
        self.resume_all.set_visible(bool(counts[2]))
        self.clear.set_visible(self.current == 3 and bool(counts[3]))
        self.stack.set_visible_child_name('list' if shown else 'empty')
        if not shown:
            if query:
                text = ('No matches', 'Try a different file name.')
            elif self.current:
                text = ('Nothing here yet', 'Choose All downloads to see the full list.')
            else:
                text = ('Ready to download', 'Add a link, drop it here, or send one from Chrome.')
            self.empty_title.set_text(text[0])
            self.empty_hint.set_text(text[1])
        self.speed.set_text(size(sum(j.get('speed', 0) for j in self.jobs)) + '/s')
        self.summary.set_text('   {} active    ·    {} queued'.format(
            len(self.work), sum(j['state'] == 'Queued' for j in self.jobs)))
        path = self.config['folder']
        self.destination.set_text(path.replace(os.path.expanduser('~') + '/', '~/', 1))
        self.destination.set_tooltip_text(path)

    def tick(self):
        if self.pending and not self.review:
            self.next_review()
        changed = False
        for j in self.jobs:
            worker = self.work.get(j['id'])
            if worker:
                alive = worker.is_alive()
                info = worker.info.copy()
                if (alive and isinstance(worker, engine.Transfer) and worker.parked.is_set()
                        and worker.hold.is_set() and not worker.stop.is_set()):
                    self.held[j['id']] = self.work.pop(j['id'])
                    info.update(state='Paused', speed=0)
                    changed = True
                elif alive and (worker.stop.is_set() or j['state'] == 'Pausing'):
                    info['state'] = 'Pausing'
                elif alive and info['state'] not in ACTIVE:
                    info['state'] = 'Downloading'
                j.update(info)
                if not alive:
                    if j['state'] == 'Finished':
                        try:
                            j['file_identity'] = removal.identity(j)
                        except (OSError, ValueError):
                            pass
                    del self.work[j['id']]
                    changed = True
            if (not self.closing and j['state'] == 'Queued' and
                    len(self.work) < self.config['parallel']):
                worker = self.held.pop(j['id'], None)
                if worker:
                    worker.unpause()
                else:
                    worker = (video.VideoTransfer(j, self.config['connections']) if j.get('video') else
                              engine.Transfer(j, DATA, self.config['connections']))
                    worker.start()
                self.work[j['id']] = worker
                j['state'] = 'Connecting'
                changed = True
        if changed:
            self.save()
        if changed or self.work:
            self.refresh()
        if self.closing and not self.work:
            Gtk.main_quit()
            return False
        return True

    def close(self, *args):
        if self.closing:
            return True
        if self.work or self.held or any(j['state'] == 'Queued' for j in self.jobs):
            live = self.held or any(getattr(w, 'streaming', False) for w in self.work.values())
            detail = ('Quitting closes a live connection. The server may require a restart. '
                      'Cancel and minimize SwiftGet to keep the connection open.' if live else
                      'Cancel to keep downloading. You can minimize the window while downloads run.')
            if not self.notice('Pause downloads and quit?', detail, True):
                return True
        self.quit()
        return True

    def quit(self):
        self.closing = True
        if self.details:
            self.details.close()
        self.w.set_sensitive(False)
        self.w.set_title('SwiftGet • Saving progress…')
        for key, worker in self.held.items():
            worker.stop.set()
            self.work[key] = worker
        self.held.clear()
        self.pause_all_jobs()


def main(argv):
    bridge.prepare()
    listener = bridge.listen()
    from_browser = argv == ['--from-browser']
    if not listener:
        if not from_browser:
            result = bridge.send({'action': 'review' if argv else 'open', 'urls': argv}, False)
            if not result['ok']:
                sys.exit(result['error'])
        return
    lock, server = listener
    try:
        init_gtk()
        ui = Manager(server)
        if argv and not from_browser:
            try:
                ui.enqueue(argv)
            except Exception as exc:
                ui.notice('Could not add links', str(exc))
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, ui.quit)
        Gtk.main()
    finally:
        server.close()
        engine.unlink(bridge.SOCKET)
        lock.close()


if __name__ == '__main__':
    main(sys.argv[1:])
