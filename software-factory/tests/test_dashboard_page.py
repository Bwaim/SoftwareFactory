from conftest import SF

PAGE = (SF / "lib" / "factory" / "web" / "dashboard.html").read_text()


def test_modal_has_fixed_bar_and_scrolling_content():
    assert "#modal .bar" in PAGE and "#modal .content" in PAGE
    assert "max-height: calc(100vh - 2rem)" in PAGE


def test_artifact_viewer_is_dismissable():
    assert "dismissable: true" in PAGE
    assert 'e.key !== "Escape"' in PAGE
    assert "Discard the typed text?" in PAGE
    assert "pressedOnBackdrop" in PAGE


def test_card_has_countdown_and_check_now():
    assert "data-next-check" in PAGE and "Next check in" in PAGE
    assert "Check now" in PAGE and "Checking…" in PAGE
    assert "/check`" in PAGE


def test_empty_columns_shrink_and_hide_clean():
    assert ".column.no-tasks { flex: 0 0 auto; min-width: 104px; min-height: 0; padding: 0; background: none; }" in PAGE
    assert '"column" + (empty ? " no-tasks" : "")' in PAGE
    # Only the header shows; screen readers still hear that the column is empty.
    assert 'el("p", { class: "visually-hidden" }, "No tasks here")' in PAGE
    rules = [line for line in PAGE.splitlines() if line.startswith(".column.no-tasks")]
    assert len(rules) == 3 and not any("dashed" in line for line in rules)
    assert 'name === "Done" && !empty' in PAGE
    # `.empty` is the empty board, with a 60vh minimum height.
    assert ".column.empty" not in PAGE and '" empty"' not in PAGE


def test_view_tabs_are_folder_tabs_not_pills():
    assert "header nav { display: flex; gap: 4px; align-self: stretch; align-items: flex-end; margin-bottom: -1px; }" in PAGE
    assert "padding: 0 24px; min-height: 48px;" in PAGE and 'class="tagline"' not in PAGE
    header = PAGE[PAGE.index("<header>"):PAGE.index("</header>")]
    assert 'id="tab-tasks"' in header and 'id="tab-backlog"' in header
    # A tab switches the whole page under the header: Backlog hides every side column and names its workspace instead.
    assert 'byId("detail").hidden = !d || state.view !== "tasks";' in PAGE
    assert "`Backlog of ${ws.name}`" in PAGE
    assert "border-bottom: 0; border-radius: 12px 12px 0 0;" in PAGE
    assert "button.tab.on, button.tab.on:hover { background: var(--bg); color: var(--brand-pink);" in PAGE
    assert 'tab.setAttribute("aria-current", "page")' in PAGE
    # The filled pink pill is for Launch only.
    assert "button.tab.on, button.tab.on:hover { background: var(--accent)" not in PAGE


def test_settings_tab_holds_theme_and_terminal_switches():
    header = PAGE[PAGE.index("<header>"):PAGE.index("</header>")]
    assert 'id="tab-settings">Settings</button>' in header
    # The theme moved from a header button to a switch in Settings.
    assert "theme-toggle" not in PAGE and 'switchRow("set-dark", "Dark mode"' in PAGE
    assert 'switchRow("set-term", "Open the terminal with the details"' in PAGE
    assert 'role: "switch"' in PAGE
    # Selecting a task opens the columns last left open: the terminal only when the setting is on, which is the default.
    select = PAGE[PAGE.index("function selectTask("):PAGE.index("function toggleTask(")]
    assert "const panels = selectPanels();" in select
    assert "loadFlag(TERM_ON_SELECT_KEY, true)" in PAGE[PAGE.index("function selectPanels("):PAGE.index("function rememberPanels(")]
    assert 'const PALETTE_KEY = "factory.palette";' in PAGE
    assert '["nextorian", "Nextorian"], ["greyscale", "Greyscale"], ["monochrome", "Monochrome"], ["retropunk", "Retropunk"], ["wachovsky", "Wachovsky"]' in PAGE
    settings = PAGE[PAGE.index("function settingsView()"):PAGE.index("const EVENT_LABELS")]
    assert settings.index("themePicker()") < settings.index('switchRow("set-dark"')
    assert 'type: "radio", name: "palette"' in PAGE and 'el("legend", {}, "Theme")' in PAGE
    assert 'class: "swatch", "data-palette": name' in PAGE
    assert "Use the dark version of the theme. The pipeline editor follows these choices." in PAGE
    assert "if (state.live.term) state.live.term.options.theme = liveTheme();" in PAGE
    # Keyboard focus on the checked option must not hide under its outline: a separate ring outside it.
    assert ".palette-option:has(input:focus-visible) { box-shadow: 0 0 0 5px var(--bg), 0 0 0 7px var(--fg); }" in PAGE
    assert ".palette-option:has(input:checked) { outline: 2px solid var(--brand-pink); outline-offset: 1px; }" in PAGE
    assert "state.term.open = panels.term;" in select and "state.panel.details = state.term.open = true;" not in select


def test_selected_card_stands_out():
    rule = PAGE[PAGE.index(".card.selected {"):PAGE.index("\n", PAGE.index(".card.selected {"))]
    assert "0 0 0 2px var(--brand-pink)" in rule and "color-mix(in srgb, var(--brand-pink) 10%, var(--panel))" in rule


def test_no_fullscreen_button():
    # The window's own macOS full screen does it: the header has no button for it.
    assert "fullscreen" not in PAGE.lower() and "icon-button" not in PAGE


def test_focus_asks_terminal_app():
    assert "terminal_app" in PAGE and "Which terminal app shows Herdr?" in PAGE


def test_card_shows_display_name_and_rename_error():
    assert "t.display_name" in PAGE and "Rename failed" in PAGE


def test_cancel_button_and_dialog():
    for text in ["Cancel task", "Keep task", "Cancelling…", "Loading…", "/cancel/dry-run", "openCancel", "state.removed"]:
        assert text in PAGE
    assert "confirm(" not in PAGE


def test_workspace_picker_and_routes():
    for text in ['id="ws-picker"', "Workspaces", "GLOBAL_API", "/api/w/", "selectWorkspace", "factory.hiddenColumns.", "renderWorkspacePicker", "startRename", "openDeleteWorkspace", "openAddWorkspace"]:
        assert text in PAGE
    assert "No workspace. Open the workspace menu at the top left to add a factory." in PAGE
    assert 'aria-current": ws.id === state.ws ? "true" : null' in PAGE


def func_src(name):
    start = PAGE.index(f"function {name}(")
    return PAGE[start:PAGE.index("\n}\n", start)]


def header_html():
    return PAGE[PAGE.index("<header>"):PAGE.index("</header>")]


def test_workspace_picker_sits_in_the_header_before_the_views():
    header = header_html()
    assert '<details id="ws-picker" class="more">' in header
    assert header.index('class="brand"') < header.index('id="ws-picker"') < header.index('<nav aria-label="Views">')
    for text in ('id="ws-button"', '<div class="menu ws-panel" role="group" aria-label="Workspaces">', 'id="ws-list"', 'id="ws-add"', "+ Add a workspace"):
        assert text in header
    # Shown on every view in the button layout: only the layout setting hides it.
    assert PAGE.count('byId("ws-picker").hidden') == 1


def test_workspace_button_labels():
    assert "function renderWorkspaceButton()" in PAGE and "function othersNeedingYou()" in PAGE
    fn = func_src("renderWorkspaceButton")
    assert '`Workspace: ${ws.name}` + (ws.error ? ", has an error" : "") + (others > 0 ? `, ${others} tasks need you in other workspaces` : "") + ". Choose a workspace"' in fn
    assert '"No workspace. Choose a workspace"' in PAGE
    assert "renderWorkspaceButton();" in PAGE[PAGE.index("function render() {"):PAGE.index("function mainView()")]


def test_workspace_button_truncates_long_names():
    assert "#ws-button .ws-current { max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 18px; font-weight: 700; }" in PAGE


def test_workspace_list_scrolls_and_add_stays_visible():
    assert "#ws-picker .ws-panel { z-index: 16; width: 280px; max-width: min(calc(100vw - 32px), var(--ws-room, 280px)); max-height: calc(100vh - var(--ws-top, 120px) - 16px); display: flex; flex-direction: column; }" in PAGE
    assert "#ws-list { flex: 1 1 auto; min-height: 0; overflow-y: auto; padding: 4px; }" in PAGE
    assert "#ws-picker .ws-add { flex: none;" in PAGE


def test_workspace_add_flow_texts():
    for text in ["no_factory", "Set up and add", "Library folder", "Choose folder…", "/api/workspaces/pick-folder", "/api/host", "Rename", "In a git repository, the factory adds two lines to .git/info/exclude, so git does not track these files.",
                 "Init keeps files that exist.", "/path/to/folder"]:
        assert text in PAGE
    for text in ["/path/to/repository", "Git does not track these files."]:
        assert text not in PAGE
    assert "Remove ${ws.name} from the dashboard? The repository and its tasks stay on disk. Done checks of this workspace stop. The workspace comes back when a task in this repository waits for a done check, when you resume a task in it, or when you run \\`factory dashboard\\` in it." in PAGE


def test_workspace_menu_reuses_task_menu():
    assert PAGE.count("function closeMenus") == 1
    assert PAGE.count("function menuOpen") == 1


def test_editor_page_uses_workspace_routes():
    editor = (SF / "lib" / "factory" / "web" / "editor.html").read_text()
    assert "GLOBAL_API" in editor and "/api/w/" in editor


def test_refresh_ignores_stale_responses():
    assert "generation: state.generation + 1" in PAGE
    assert PAGE.count("state.generation !== ") == 2


def test_settings_popup():
    for text in ['button("Settings"', "openSettings", "/api/settings", "/api/settings/save", "/api/server-settings",
                 "Repository", "Built-in step settings", "Server", "Add column", "moves_needed", "Unhide",
                 "Create the folder if it is missing", "No hidden steps.", "Used by the built-in step `create-worktree` only.",
                 "Applies to all workspaces.", "Set by FACTORY_POLL_SECONDS (", "https://nextory.atlassian.net/browse/{key}",
                 "Save rewrites .factory/factory.yaml and .factory/config.yaml. Comments in these files are lost."]:
        assert text in PAGE
    assert "server-settings" in PAGE[PAGE.index("const GLOBAL_API"):PAGE.index("\n", PAGE.index("const GLOBAL_API"))]


def test_worktree_folder_has_a_folder_picker():
    """A new workspace asks for the worktree folder: pick it with the macOS folder picker instead of typing its full path."""
    assert 'const FOLDER_SETTINGS = new Set(["create-worktree.worktree_root"]);' in PAGE
    # In Settings.
    assert 'field("Worktree folder", hinted(folderRow(root, out, picker), stepHint))' in PAGE
    # In the launch dialog, when the folder is missing.
    assert "const [pipelines, picker] = await Promise.all([api(\"/api/pipelines\"), folderPicker()]);" in PAGE
    assert "FOLDER_SETTINGS.has(`${m.step}.${m.key}`) ? folderRow(value, problem, picker) : el(\"div\", { class: \"row\" }, value)" in PAGE


def test_launch_popup_opens_editor_on_a_new_pipeline():
    assert 'button("Create a pipeline"' in PAGE
    assert 'new_pipeline: "1"' in PAGE and "createPipelineButton, closeButton(\"Cancel\")" in PAGE
    editor = (SF / "lib" / "factory" / "web" / "editor.html").read_text()
    assert 'else if (params.get("new_pipeline")) openModel(emptyModel(), null);' in editor


def test_launch_highlights_check_until_the_check_passes():
    """The pink button is the next click: Check first, then Launch once the check passed. A change moves it back to Check and
    drops the stale check result."""
    assert 'const launchButton = button("Launch", async () => {' in PAGE
    assert '}, { disabled: true });\n  const checkUsable' in PAGE
    assert 'checkButton.classList.toggle("primary", checkUsable && !ready);' in PAGE
    assert 'launchButton.classList.toggle("primary", ready);' in PAGE
    assert "form.ticket++; clear(reportBox); highlightNext(); };" in PAGE
    assert "launchButton.disabled = !(report.ok && state.info.adapter.ok);\n    highlightNext();" in PAGE


def test_launch_modal_has_import():
    assert 'button("Import"' in PAGE
    assert 'import: "1"' in PAGE


def test_migration_commit_notice():
    for text in ['id="migration"', "library_commit", "The factory migrated the library. These files are not committed:", "Commit to library", "/api/library/commit"]:
        assert text in PAGE


def test_dashboard_tells_the_app():
    assert 'messageHandlers?.captn?.postMessage(msg)' in PAGE
    assert 'tellApp("unreachable")' in PAGE and 'tellApp("reachable")' in PAGE


def test_editor_tells_the_app():
    editor = (SF / "lib" / "factory" / "web" / "editor.html").read_text()
    assert 'tellApp("unreachable")' in editor
    assert "Server stopped. Reload the editor after Start. Unsaved changes are lost." in editor


def test_editor_banner_can_be_shown_by_the_app():
    editor = (SF / "lib" / "factory" / "web" / "editor.html").read_text()
    assert "function showServerStopped() { showError(SERVER_STOPPED); }" in editor
    assert "if (window.webkit?.messageHandlers?.captn) showServerStopped();" in editor


def test_dashboard_pings_while_a_popup_is_open():
    assert "if (!force && (state.dragging || modalOpen())) return pingServer();" in PAGE
    assert 'try { await api("/api/ping", undefined, true, true); tellApp("reachable"); } catch (e) { serverUnreachable(); }' in PAGE
    assert 'function serverUnreachable() { state.pollFailed = true; byId("offline").hidden = false; tellApp("unreachable"); }' in PAGE


def test_update_banner_texts():
    assert '<div id="update-banner" hidden></div>' in PAGE
    assert "New version ${" in PAGE and "is available (you have ${" in PAGE
    assert "tasks are running. They continue, and their next steps use the new version. Update now?" in PAGE
    assert "1 task is running. It continues, and its next steps use the new version. Update now?" in PAGE
    assert "Updating…" in PAGE and "The update failed." in PAGE and "CAPTN is updated to ${" in PAGE
    assert "install.sh reported an error. See ${" in PAGE


def test_updated_notice_leaves_the_url():
    assert "history.replaceState" in PAGE
    block = PAGE.split("history.replaceState")[0].rsplit("\nfunction ", 1)[1]
    assert '"updated"' in block and '"warn"' in block


def test_update_banner_calls():
    assert "/api/update/run" in PAGE and "/api/update/dismiss" in PAGE and "/api/update/close" in PAGE
    assert "UPDATE_CHECK_MS = 3600000" in PAGE and "UPDATED_NOTICE_MS = 10000" in PAGE
    assert 'tellApp("navigate:" + url)' in PAGE and "location.assign(url)" in PAGE
    assert "|update" in PAGE.split("const GLOBAL_API")[1].split("\n")[0]


def test_update_confirm_is_not_a_browser_dialog():
    block = PAGE.split("function checkUpdate")[1].split("\nfunction ")[0]
    assert "confirm(" not in block and "alert(" not in block


def test_menus_close_from_the_event_path():
    assert "function closeMenus(keep = [])" in PAGE
    assert "e.composedPath()" in PAGE
    assert 'e.target.closest && e.target.closest("details.more")' not in PAGE


def test_escape_closes_the_innermost_menu_first():
    assert "function innermostOpenMenu()" in PAGE
    handler = PAGE[PAGE.index("function innermostOpenMenu()"):PAGE.index("function render() {")]
    assert 'document.addEventListener("keydown"' in handler and "innermostOpenMenu()" in handler.split('document.addEventListener("keydown"')[1]


def test_choosing_in_the_picker_closes_it():
    assert "closePicker();" in func_src("workspaceNameButton")
    menu = PAGE[PAGE.index("function workspaceMenu("):PAGE.index("function renameField(")]
    assert menu.count("closePicker();") == 2  # Settings and Delete; Rename keeps the picker open


def test_rename_end_rerenders_the_open_picker():
    rename = PAGE[PAGE.index("function renameField("):PAGE.index("function workspaceRow(")]
    assert "await refresh(true);\n    renderWorkspacePicker(true);" in rename
    assert rename.count("renderWorkspacePicker(true)") == 2  # Enter, Escape (blur swaps only its own field)


def test_closing_the_picker_renders_what_a_poll_skipped():
    assert "staleGen: null" in PAGE
    assert "if (!force && menuOpen()) { state.staleGen = state.generation; return; }" in PAGE
    assert "state.staleGen = null;" in PAGE[PAGE.index("function render() {"):PAGE.index("function mainView()")]
    toggle = PAGE[PAGE.index('byId("ws-picker").addEventListener("toggle"'):]
    toggle = toggle[:toggle.index("\n});")]
    assert "state.renaming = null;" in toggle
    assert "if (state.staleGen === state.generation && !menuOpen() && !modalOpen()) render();" in toggle
    assert "renderWorkspaceButton();" in toggle and "renderWorkspacePicker(true);" in toggle


def test_row_menus_are_fixed_and_flip_up():
    assert "function placeRowMenu(details)" in PAGE and "function closeRowMenus()" in PAGE
    assert "#ws-list .more .menu { position: fixed; z-index: 17; }" in PAGE
    menu = PAGE[PAGE.index("function workspaceMenu("):PAGE.index("function renameField(")]
    assert '"toggle"' in menu and "placeRowMenu(" in menu


def test_row_menus_close_on_list_scroll():
    assert 'byId("ws-list").addEventListener("scroll", closeRowMenus' in PAGE


def test_page_scroll_closes_the_picker_unless_renaming():
    assert 'window.addEventListener("scroll", onPageScroll, { passive: true });' in PAGE
    body = PAGE[PAGE.index("function onPageScroll()"):][:120]
    assert "if (state.renaming) return;" in body and "closePicker();" in body


def test_row_menu_and_panel_use_the_viewport_without_scrollbar():
    for name in ("function placeRowMenu(", "function placeWorkspacePanel("):
        body = PAGE[PAGE.index(name):][:700]
        body = body[:body.index("\n}\n")]
        assert "innerWidth" not in body.replace("documentElement.clientWidth", "")
        assert "innerHeight" not in body.replace("documentElement.clientHeight", "")
        assert "document.documentElement.client" in body


def test_resize_replaces_the_panel_when_open():
    assert "function onPageResize()" in PAGE
    body = PAGE[PAGE.index("function onPageResize()"):][:200]
    assert "closeRowMenus();" in body and "placeWorkspacePanel();" in body
    assert 'window.addEventListener("resize", onPageResize);' in PAGE


def test_picker_spans_the_screen_on_phones():
    phone = PAGE[PAGE.index("@media (max-width: 600px) {"):]
    phone = phone[:phone.index("\n}")]
    assert "#ws-picker .ws-panel { position: fixed; top: var(--ws-top, 120px); left: 16px; right: 16px; width: auto; max-width: none; }" in phone
    assert "function placeWorkspacePanel()" in PAGE
    assert "--ws-room" in PAGE[PAGE.index("function placeWorkspacePanel()"):][:500]


def test_closing_the_picker_does_not_render_under_a_modal():
    toggle = PAGE[PAGE.index('byId("ws-picker").addEventListener("toggle"'):]
    toggle = toggle[:toggle.index("\n});")]
    assert "if (state.staleGen === state.generation && !menuOpen() && !modalOpen()) render();" in toggle


def test_rename_end_returns_focus_to_the_row():
    assert '"data-ws": ws.id' in PAGE
    rename = PAGE[PAGE.index("function renameField("):PAGE.index("function workspaceRow(")]
    assert rename.count("focusWorkspaceName(ws.id)") == 2
    blur = rename[rename.index('addEventListener("blur"'):]
    assert "focusWorkspaceName" not in blur
    assert "CSS.escape" in PAGE[PAGE.index("function focusWorkspaceName("):][:300]


def test_final_fixes_header_media_query():
    start = PAGE.index("@media (max-width: 1200px) {")
    block = PAGE[start:PAGE.index("\n}\n", start)]
    assert "tagline" not in block
    assert "#ws-button .ws-current { max-width: 160px; }" in block
    assert start < PAGE.index("@media (max-width: 900px) {")


def test_final_fixes_picker_focus_and_aria():
    assert 'closePicker(); byId("ws-button").focus(); selectWorkspace(ws.id);' in func_src("workspaceNameButton")
    assert 'el("button", { class: "name", type: "button", "data-ws": ws.id, title: ws.path, "aria-current": ws.id === state.ws ? "true" : null,' in func_src("workspaceNameButton")
    assert ".ws .warn, #ws-button .warn { color: var(--err); font-weight: 700; }" in PAGE
    assert "const summary = byId" in func_src("renderWorkspaceButton")
    assert "const button =" not in func_src("renderWorkspaceButton")


def test_final_fixes_initial_button_and_replace_after_rename():
    assert '<summary id="ws-button" aria-label="Choose a workspace"><span class="ws-text"><span class="ws-label">Workspace</span><span class="ws-current">Workspaces</span></span><span class="ws-chev" aria-hidden="true">▾</span></summary>' in PAGE
    fn = func_src("renameField")
    assert 'if (byId("ws-picker").open) placeWorkspacePanel();' in fn
    assert fn.index("renderWorkspacePicker(true);\n    if (byId") < fn.index("focusWorkspaceName(ws.id);\n  });\n  input.addEventListener(\"blur\"")


def test_rename_blur_keeps_the_pending_click_target():
    # A blur from a mousedown on another row must not rebuild #ws-list, or the pressed button is replaced and its click is lost.
    rename = PAGE[PAGE.index("function renameField("):PAGE.index("function workspaceRow(")]
    blur = rename[rename.index('addEventListener("blur"'):]
    blur = blur[:blur.index("\n")]
    assert "renderWorkspacePicker" not in blur
    assert "input.replaceWith(workspaceNameButton(ws))" in blur
    assert "function workspaceNameButton(ws)" in PAGE
    row = PAGE[PAGE.index("function workspaceRow("):PAGE.index("function renderWorkspacePicker(")]
    assert "workspaceNameButton(ws)" in row


def test_workspace_button_is_a_card_between_logo_and_tabs():
    header = header_html()
    assert header.index('class="brand"') < header.index('id="ws-picker"') < header.index('<nav aria-label="Views">')
    # A block as tall as the header, on the panel colour with a pink bottom edge like the current tab.
    assert "#ws-picker { align-self: stretch; display: flex; }" in PAGE
    assert "#ws-picker > summary { gap: 14px; align-self: stretch; height: auto; min-width: 260px; max-width: 340px; padding: 0 20px; border: 0; border-bottom: 3px solid var(--brand-pink); border-radius: 0; background: var(--panel); letter-spacing: normal; font-weight: 400; }" in PAGE
    assert "#ws-button .ws-label { font-size: 10px; font-weight: 700; letter-spacing: .12em; text-transform: uppercase; color: var(--link); }" in PAGE
    assert "#ws-button .ws-chev { flex: none; width: 28px; height: 28px; border-radius: 50%; background: var(--raised); display: grid; place-items: center; font-size: 12px; color: var(--muted); }" in PAGE
    fn = func_src("renderWorkspaceButton")
    assert 'el("span", { class: "ws-text" }, el("span", { class: "ws-label" }, "Workspace"), el("span", { class: "ws-current" }, ws ? ws.name : "No workspace"))' in fn
    assert 'el("span", { class: "ws-chev", "aria-hidden": "true" }, "▾")' in fn
    assert fn.index('class: "ws-text"') < fn.index("count badge") < fn.index('class: "ws-chev"')


def test_workspace_layout_setting_is_stored_with_button_by_default():
    assert 'const WORKSPACE_LAYOUT_KEY = "factory.workspaceLayout";' in PAGE
    fn = func_src("workspaceLayout")
    assert 'try { return localStorage.getItem(WORKSPACE_LAYOUT_KEY) === "column" ? "column" : "button"; } catch (e) { return "button"; }' in fn
    save = func_src("setWorkspaceLayout")
    assert "try { prefSet(WORKSPACE_LAYOUT_KEY, layout); } catch (e) {}" in save
    for text in ("closePicker();", "renderWorkspacePanel();", "render();", "renderWorkspacePicker(true);"):
        assert text in save


def test_settings_offers_the_workspace_layout():
    settings = func_src("settingsView")
    assert settings.index("themePicker(),") < settings.index("workspaceLayoutPicker(),") < settings.index('switchRow("set-dark"')
    fn = func_src("workspaceLayoutPicker")
    assert 'el("fieldset", { class: "theme-picker" },' in fn
    assert 'el("legend", {}, "Workspaces")' in fn
    assert 'el("p", { class: "muted" }, "How you choose the workspace.")' in fn
    assert 'type: "radio", name: "ws-layout", value, checked: value === layout, onchange: () => setWorkspaceLayout(value)' in fn
    for text in ('["button", "Button in the header", "A button next to the logo opens the list of workspaces, on every view."]',
                 '["column", "Column on the left", "The list stays on the left of the Tasks view. Its tab hides it, and its edge changes its width."]'):
        assert text in PAGE
    assert ".ws-layout-options { display: flex; flex-direction: column; gap: 8px; }" in PAGE


def test_render_shows_only_the_chosen_workspace_layout():
    fn = func_src("renderWorkspaceLayout")
    assert 'byId("ws-picker").hidden = layout !== "button";' in fn
    assert 'byId("lcol-ws").hidden = layout !== "column" || state.view !== "tasks";' in fn
    assert "const layout = workspaceLayout();" in fn
    assert "renderWorkspaceLayout();" in func_src("render")
    # Also before the first fetch, so the page never shows both, or the wrong one, while it loads.
    assert 'renderWorkspacePanel();\nrenderWorkspaceLayout();\n' in PAGE


def test_one_renderer_fills_the_active_workspace_list():
    assert 'function workspaceListHost() { return byId(workspaceLayout() === "column" ? "sidebar" : "ws-list"); }' in PAGE
    fn = func_src("renderWorkspacePicker")
    assert "if (!force && (menuOpen() || state.renaming)) return;" in fn
    # The inactive host is cleared, so a row and its data-ws id never exist twice.
    assert 'clear(byId(column ? "ws-list" : "sidebar"));' in fn
    assert "const host = clear(workspaceListHost());" in fn
    assert "for (const ws of state.workspaces) host.append(workspaceRow(ws));" in fn
    assert "renderSidebar" not in PAGE
    for name in ("startRename", "focusWorkspaceName"):
        body = func_src(name)
        assert "workspaceListHost().querySelector(" in body
        assert 'byId("ws-list")' not in body


def test_workspace_column_has_the_old_side_head():
    fn = func_src("renderWorkspacePicker")
    assert 'if (column) host.append(el("div", { class: "side-head" }, el("h2", {}, "Workspaces"), el("button", { type: "button", class: "add", "aria-label": "Add a workspace", title: "Add a workspace", onclick: () => openAddWorkspace().catch(() => {}) }, "+")));' in fn
    for text in ("#sidebar .side-head { display: flex; align-items: center; justify-content: space-between; padding: 0 4px 8px; }",
                 "#sidebar .add { min-height: 28px; min-width: 28px; padding: 0; font-size: 16px; }",
                 "#sidebar { flex: 0 0 var(--ws-w, 220px); width: var(--ws-w, 220px);",
                 "#sidebar[hidden] + .resizer { display: none; }",
                 "#lcol-ws { flex: none; display: flex; min-height: 0; }"):
        assert text in PAGE


def test_workspace_column_markup_sits_before_the_board():
    layout = PAGE[PAGE.index('<div class="layout">'):PAGE.index('<div class="workspace">')]
    for text in ('<div id="lcol-ws">', '<div id="ws-pane">', '<aside id="sidebar" aria-label="Workspaces"></aside>',
                 '<div class="resizer" id="resize-ws" role="separator" aria-orientation="vertical" aria-label="Resize the workspaces" tabindex="0"></div>',
                 '<button type="button" class="rail-tab" id="ws-tab" aria-controls="sidebar" aria-expanded="true"><span class="label">Workspaces</span><span class="chev" aria-hidden="true">◂</span></button>'):
        assert text in layout


def test_workspace_column_stacks_above_the_board_on_phones():
    phone = PAGE[PAGE.index("@media (max-width: 600px) {"):]
    phone = phone[:phone.index("\n}")]
    for text in ("#lcol-ws { flex-direction: column; }", "#lcol-ws #ws-tab { display: none; }", "#ws-pane { width: 100%; }", "#ws-pane #sidebar { flex: 1; }",
                 "#sidebar, #sidebar[hidden] { display: flex !important; flex: none; width: auto; border-right: 0; border-bottom: 1px solid var(--panel-line); }"):
        assert text in phone


def test_row_menus_in_the_column_keep_the_old_placement():
    assert "#sidebar .ws .more .menu { left: auto; right: 0; }" in PAGE
    assert "#ws-list .more .menu { position: fixed; z-index: 17; }" in PAGE
    fn = func_src("placeRowMenu")
    assert fn.startswith('function placeRowMenu(details) {\n  if (!details.closest("#ws-list")) return;')


def test_empty_state_names_the_way_to_add_in_each_layout():
    fn = func_src("mainView")
    assert '"No workspace. Click + to add a factory."' in fn
    assert '"No workspace. Open the workspace menu at the top left to add a factory."' in fn
    assert 'workspaceLayout() === "column"' in fn


def test_sonar_spinner_shows_wherever_the_page_waits():
    """One loader, CAPTN's sonar: a pink sweep and a pink contact on a neutral dial, white on a pink button."""
    assert '<svg class="spinner" viewBox="0 0 20 20"' in PAGE and 'class="sweep"' in PAGE and 'class="blip"' in PAGE
    assert ".spinner { width: 1em; height: 1em; flex: none; vertical-align: -0.15em; --spin-accent: var(--brand-pink); }" in PAGE
    assert "button.primary .spinner { --spin-accent: currentColor; }" in PAGE
    assert "@media (prefers-reduced-motion: reduce) { .spinner .sweep, .spinner .blip { animation: none; }" in PAGE
    # Every button that waits shows it, after a short delay so an instant action does not flash it.
    assert "try { await withSpinner(b, onclick); } catch (e) {}" in PAGE
    assert "const SPINNER_DELAY_MS = 150;" in PAGE
    # The places that already waited with a text now show it too.
    assert 'busyButton("Checking…")' in PAGE and "setBusy(go, on);" in PAGE
    assert 'setUpdateBanner(loading("Updating…"),' in PAGE
    assert 'el("div", { class: "muted" }, loading())' in PAGE and 'el("div", {}, loading())' in PAGE
    assert 'setTermStatus(false, "Connecting…", true);' in PAGE
    assert PAGE.count("withSpinner(e.currentTarget, () => openArtifact(") == 3


def test_cards_that_need_the_user_have_a_status_edge():
    """Blocked (or needing attention) and awaiting-approval cards get a left edge in their status colour, in every palette."""
    assert ".card.s-blocked { border-left: 4px solid var(--attn-dot); padding-left: 11px; }" in PAGE
    assert ".card.s-awaiting_approval { border-left: 4px solid var(--approval-dot); padding-left: 11px; }" in PAGE


def test_current_step_takes_the_task_status_colour():
    """The current step is red when the task needs you, amber when it waits for approval, green when it runs."""
    assert 'list.append(el("li", { class: s.state + (inside ? " inside" : "") + (s.state === "current" && tone ? " st-" + tone : "") }' in PAGE
    for tone, token in (("attn", "attn"), ("approval", "approval"), ("active", "active")):
        assert f".steps .current.st-{tone} .mark {{ border-color: var(--{token}-dot); background: var(--{token}-dot); box-shadow: 0 0 0 4px var(--{token}-bg); }}" in PAGE
        assert f".steps .current.st-{tone} .now {{ color: var(--{token}-fg); background: var(--{token}-bg); }}" in PAGE
    # Without a status tone, the current step uses the palette's highlight and a neutral "now", never the status red.
    assert "box-shadow: 0 0 0 4px color-mix(in srgb, var(--brand-pink) 25%, transparent); }" in PAGE
    assert "color: var(--neutral-fg); background: var(--raised);" in PAGE[PAGE.index(".steps .now {"):PAGE.index(".steps .now {") + 200]


def test_selected_tasks_open_the_columns_last_left_open():
    remember = PAGE[PAGE.index("function rememberPanels("):PAGE.index("function setPanelOpen(")]
    assert "if (!state.detail || !(state.panel.details || state.term.open)) return;" in remember
    assert "saveFlag(DETAILS_ON_SELECT_KEY, state.panel.details);" in remember and "saveFlag(TERM_ON_SELECT_KEY, state.term.open);" in remember
    assert "rememberPanels();" in PAGE[PAGE.index("function setPanelOpen("):PAGE.index("function renderWorkspacePanel(")]
    # Clicking the selected task closes both columns without changing what the next task opens.
    assert "rememberPanels" not in PAGE[PAGE.index("function toggleTask("):PAGE.index("function revealTaskColumn(")]
    assert "return { details: details || !term, term };" in PAGE


def test_pipelines_tab_sits_between_backlog_and_settings():
    header = header_html()
    assert header.index('id="tab-backlog"') < header.index('id="tab-pipelines">Pipelines</button>') < header.index('id="tab-settings"')
    assert 'for (const view of ["tasks", "backlog", "pipelines", "settings"]) {' in PAGE
    assert 'if (state.view === "pipelines") return pipelinesView();' in PAGE
    # Opening the tab reloads both lists; switching workspace drops them.
    assert 'byId("tab-pipelines").addEventListener("click", () => { if (state.share) { state.share.pipelines = state.share.steps = null; } setView("pipelines"); });' in PAGE
    assert 'if (switched) { url.hash = ""; state.share = null; }' in func_src("setWorkspace")


def test_the_tab_lists_pipelines_then_steps_over_the_whole_width():
    assert 'for (const kind of ["pipeline", "step"]) root.append(shareSection(kind, ws));' in func_src("pipelinesView")
    assert 'pipeline: { list: "pipelines", api: "/api/pipelines"' in PAGE and 'step: { list: "steps", api: "/api/steps"' in PAGE
    section = func_src("shareSection")
    assert "`${k.title} of ${ws.name}`" in section and 'button(`Import ${kind}`, () => chooseBundle(kind), { cls: "primary" })' in section
    # The title takes the free space, so each Import button sits on the far right; nothing limits the width.
    assert ".page-head .page-title { flex: 1; margin: 0; }" in PAGE
    for rule in (".page-head {", ".share-list {", ".share-row {"):
        line = PAGE[PAGE.index(rule):PAGE.index("\n", PAGE.index(rule))]
        assert "max-width" not in line
    row = func_src("shareRow")
    assert 'button("Export", () => exportBundle(kind, row.id), { disabled: row.level === "builtin", hint: SHARE_KINDS[kind].builtin })' in row
    exp = func_src("exportBundle")
    assert 'await api("/api/share/export", { kind, id });' in exp
    assert "status = { text: await saveBundle(text, result.filename), warnings: result.warnings };" in exp
    save = func_src("saveBundle")
    assert 'app.postMessage({ type: "save-file", filename, text })' in save and "download: filename" in save


def test_import_asks_a_new_name_when_taken_and_checks_the_kind():
    assert 'el("input", { type: "file", accept: ".json,application/json", hidden: "" })' in func_src("chooseBundle")
    preview = func_src("previewImport")
    assert 'await api("/api/share/import/dry-run", sent)' in preview and "if (newId) sent.new_id = newId;" in preview
    assert "if (plan.kind !== kind)" in preview and "if (plan.name_taken) return askNewName(kind, text, plan);" in preview
    ask = func_src("askNewName")
    assert "if (!SHARE_ID.test(id))" in ask and "await previewImport(kind, text, id);" in ask
    plan = func_src("showImportPlan")
    assert 'await api("/api/share/import", { ...sent, replace: !!plan.conflicts })' in plan
    assert 'plan.conflicts ? "Replace and import" : "Import"' in plan and "state.share = { pipelines: null, steps: null, status };" in plan


def test_help_link_follows_the_updated_time():
    header = PAGE[PAGE.index("<header>"):PAGE.index("</header>")]
    assert header.index('id="updated"') < header.index('id="help"')
    link = header[header.index('<a id="help"'):]
    link = link[:link.index("</a>")]
    assert 'href="/help/"' in link
    assert 'target="_blank"' in link and 'rel="noopener"' in link and ">Help" in link


def js_function(name):
    start = PAGE.index(f"function {name}(")
    end = PAGE.index("\n}\n", start)
    return PAGE[start:end]


def test_pipelines_tab_has_no_schedule_button():
    # Tasks are scheduled, from Launch a task and Add to the backlog; pipelines are the tools that run them.
    row = js_function("shareRow")
    assert 'button("Schedule"' not in row and "openSchedule" not in row
    assert 'button("Export"' in row


def test_scheduled_column_is_first_and_hideable():
    view = js_function("tasksView")
    assert "scheduledColumn()" in view
    assert view.index('"Scheduled"') < view.index("for (const name of allColumns()) {\n    if (state.hidden")
    assert 'toggleColumn("Scheduled")' in view or 'toggleColumn(SCHEDULED)' in view
    assert "state.schedules.length" in view


def test_board_with_only_schedules_is_not_empty():
    view = js_function("tasksView")
    first = view.splitlines()[2]
    assert "emptyBoard()" in first and "state.schedules.length" in first


def test_board_loads_schedules():
    assert 'api("/api/schedules", undefined, true)' in js_function("loadBoard")


def test_schedule_card_parts():
    card = js_function("scheduleCard") + js_function("confirmScheduleDelete")
    for part in ("row.rule", "row.next_run", "row.last_result", "On this Mac", "/api/schedules/enable",
                 "openSchedule(", "/api/schedules/remove", "the last run is still open", "row.last_error"):
        assert part in card, part


def test_schedule_prompt_fields():
    prompt = js_function("openSchedule") + js_function("repeatFields")
    for part in ('"Name"', '"Description"', "/api/pipelines/", '"Every day"', '"Weekdays"', 'type: "time"',
                 "saveSchedule(", "branchWarning("):
        assert part in prompt, part
    assert "SCHEDULE_DAYS" in prompt


def test_board_survives_a_failing_schedules_request():
    assert 'api("/api/schedules", undefined, true).catch(() => [])' in js_function("loadBoard")


def test_repeat_fields_are_shared():
    fields = js_function("repeatFields")
    for part in ("SCHEDULE_DAYS", '"Every day"', '"Weekdays"', 'type: "time"', '"Name"'):
        assert part in fields, part
    for fn in ("openSchedule", "openLaunch", "openAdd"):
        assert "repeatFields(" in js_function(fn), fn


def test_launch_form_can_repeat():
    form = js_function("openLaunch")
    for part in ("repeatSwitch(", "Save schedule", "saveSchedule("):
        assert part in form, part


def test_backlog_card_shows_and_passes_the_entry_id():
    card = js_function("backlogCard")
    assert "`${entry.id} · ${entry.title}`" in card
    assert "inputs: { backlog_id: entry.id }" in card


def test_backlog_form_can_repeat():
    form = js_function("openAdd")
    for part in ("repeatSwitch(", "Save schedule", "saveSchedule(", "/api/pipelines/", "Choose a pipeline"):
        assert part in form, part


def test_save_schedule_and_repeat_switch():
    assert "/api/schedules/save" in js_function("saveSchedule")
    assert "Repeat on a schedule" in js_function("repeatSwitch")
