-- KChat SSH: native WezTerm UI, no webview. Credentials stay on the user's PC.
local wezterm = require 'wezterm'
local act = wezterm.action
local config = wezterm.config_builder()
local sessions_path = wezterm.config_dir .. '/sessions.json'

local function read_sessions()
  local file = io.open(sessions_path, 'r')
  if not file then return {} end
  local content = file:read '*a'
  file:close()
  local ok, sessions = pcall(wezterm.json_parse, content)
  if not ok or type(sessions) ~= 'table' then
    error('sessions.json invalide : corrigez le JSON avant de relancer KChat SSH')
  end
  return sessions
end

config.ssh_domains = {}
for _, domain in ipairs(wezterm.default_ssh_domains()) do
  -- Plain SSH requires no WezTerm installation on the remote server.
  if domain.multiplexing == 'None' then table.insert(config.ssh_domains, domain) end
end
for index, session in ipairs(read_sessions()) do
  local host = session.host
  if host:find(':', 1, true) and host:sub(1, 1) ~= '[' then host = '[' .. host .. ']' end
  table.insert(config.ssh_domains, {
    name = 'kchat:' .. index .. ':' .. session.name,
    remote_address = host .. ':' .. tostring(session.port or 22),
    username = session.username ~= '' and session.username or nil,
    multiplexing = 'None',
  })
end

wezterm.on('kchat-select-ssh', function(window, pane)
  local choices = {}
  for _, domain in ipairs(config.ssh_domains) do
    table.insert(choices, { id = domain.name, label = domain.name })
  end
  if #choices == 0 then
    window:toast_notification('KChat SSH', 'Ajoutez une session avec Ctrl+Maj+N.', nil, 6000)
    return
  end
  window:perform_action(act.InputSelector {
    title = 'Connexion SSH dans un nouvel onglet',
    choices = choices,
    fuzzy = true,
    action = wezterm.action_callback(function(win, current, id)
      if id then win:perform_action(act.SpawnTab { DomainName = id }, current) end
    end),
  }, pane)
end)

wezterm.on('kchat-add-ssh', function(window, pane)
  local fields = {
    { 'name', 'Nom de la session' }, { 'host', 'Hôte DNS ou adresse IP' },
    { 'username', 'Utilisateur SSH (vide : utilisateur courant)' }, { 'port', 'Port SSH (vide : 22)' },
  }
  local values = {}
  local function prompt(index)
    if index > #fields then
      local port = tonumber(values.port ~= '' and values.port or '22')
      if values.name == '' or values.host == '' or not values.host:match('^[%w%.:%-]+$')
        or not port or port < 1 or port > 65535 or port % 1 ~= 0 then
        window:toast_notification('KChat SSH', 'Hôte, nom ou port invalide.', nil, 6000)
        return
      end
      values.port = port
      local sessions = read_sessions()
      if #sessions >= 200 then
        window:toast_notification('KChat SSH', 'Limite de 200 profils atteinte.', nil, 6000)
        return
      end
      for _, entry in ipairs(sessions) do
        if entry.name == values.name then
          window:toast_notification('KChat SSH', 'Ce nom existe déjà.', nil, 6000)
          return
        end
      end
      table.insert(sessions, values)
      local file, err = io.open(sessions_path, 'w')
      if not file then window:toast_notification('KChat SSH', tostring(err), nil, 6000); return end
      local ok, write_err = file:write(wezterm.json_encode(sessions))
      file:close()
      if not ok then window:toast_notification('KChat SSH', tostring(write_err), nil, 6000); return end
      wezterm.reload_configuration()
      window:toast_notification('KChat SSH', 'Session enregistrée. Ctrl+Maj+S pour la connexion.', nil, 6000)
      return
    end
    window:perform_action(act.PromptInputLine {
      description = fields[index][2],
      action = wezterm.action_callback(function(_, _, value)
        if value ~= nil then values[fields[index][1]] = value; prompt(index + 1) end
      end),
    }, pane)
  end
  prompt(1)
end)

wezterm.add_to_config_reload_watch_list(sessions_path)
wezterm.on('format-window-title', function() return 'KChat SSH — WezTerm' end)
config.color_scheme = 'Builtin Solarized Dark'
config.initial_cols = 120
config.initial_rows = 32
config.scrollback_lines = 10000
config.hide_tab_bar_if_only_one_tab = false
config.check_for_updates = false
config.keys = {
  { key = 'S', mods = 'CTRL|SHIFT', action = act.EmitEvent 'kchat-select-ssh' },
  { key = 'N', mods = 'CTRL|SHIFT', action = act.EmitEvent 'kchat-add-ssh' },
  { key = 'T', mods = 'CTRL|SHIFT', action = act.SpawnTab 'CurrentPaneDomain' },
  { key = 'W', mods = 'CTRL|SHIFT', action = act.CloseCurrentTab { confirm = true } },
  { key = 'C', mods = 'CTRL|SHIFT', action = act.CopyTo 'Clipboard' },
  { key = 'V', mods = 'CTRL|SHIFT', action = act.PasteFrom 'Clipboard' },
}
return config
