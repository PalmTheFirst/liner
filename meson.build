project('liner',
  version: '0.2.2',
  meson_version: '>= 1.0.0',
  license: 'GPL-3.0-or-later',
)

gnome = import('gnome')
i18n = import('i18n')
python = import('python')

app_id = 'io.github.PalmTheFirst.Liner'
py = python.find_installation('python3')
pkgdatadir = get_option('prefix') / get_option('datadir') / meson.project_name()

subdir('data')
subdir('liner')
subdir('po')

gnome.post_install(
  gtk_update_icon_cache: true,
  update_desktop_database: true,
)
