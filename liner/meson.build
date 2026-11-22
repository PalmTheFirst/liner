conf = configuration_data()
conf.set('PYTHON', py.full_path())
conf.set('pkgdatadir', pkgdatadir)
conf.set('localedir', get_option('prefix') / get_option('localedir'))

configure_file(
  input: 'liner.in',
  output: 'liner',
  configuration: conf,
  install: true,
  install_dir: get_option('bindir'),
  install_mode: 'rwxr-xr-x',
)

# Het hele pakket installeren (core/, ui/ …), zonder bouwbestanden.
install_subdir('.',
  install_dir: pkgdatadir / 'liner',
  exclude_files: ['meson.build', 'liner.in'],
  exclude_directories: ['__pycache__', 'core/__pycache__', 'core/sources/__pycache__', 'ui/__pycache__'],
)
