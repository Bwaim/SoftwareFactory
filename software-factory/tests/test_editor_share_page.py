from conftest import SF

PAGE = (SF / "lib" / "factory" / "web" / "editor.html").read_text()


def test_editor_has_share_ui():
    for text in ('"/api/share/export"', '"/api/share/import/dry-run"', '"/api/share/import"', "Replace and import",
                 "This code will run on this machine. Read it before importing.", "navigator.clipboard.writeText",
                 'params.get("import")', 'id="sharebox"', 'state.pipelines = await api("/api/pipelines")',
                 "previewed.text"):
        assert text in PAGE, text
    assert ".factory.json" in PAGE or "filename" in PAGE


def test_export_text_matches_the_server_and_downloads_through_a_blob():
    assert 'JSON.stringify(result.bundle, null, 2) + "\\n"' in PAGE
    assert "function downloadBundle(text, filename)" in PAGE and "new Blob([text]" in PAGE
    assert 'el("textarea", { readonly: ""' in PAGE and ".select()" in PAGE


def test_export_buttons_are_hidden_for_builtin_items():
    assert 'openExport("step", d.id)' in PAGE
    assert 'state.original && state.loadedLevel !== "builtin"' in PAGE and 'openExport("pipeline", state.original.id)' in PAGE


def test_import_sends_only_what_was_previewed():
    assert "previewed.target" in PAGE and "s.previewed = sent" in PAGE
    for control in ("text", "fileInput", "target"):
        assert f'for (const kind of ["input", "change"]) {control}.addEventListener(kind, reset)' in PAGE
    assert "confirm.hidden = true" in PAGE


def test_import_buttons_and_library_target():
    assert 'id="import-button"' in PAGE and PAGE.index('id="import-button"') < PAGE.index('<span class="grow"></span>')
    assert "Import a pipeline or step" in PAGE
    assert "state.library = !!info.library" in PAGE and '"Library"' in PAGE
    assert 'if (!byId("start").hidden) renderStart();' in PAGE
    assert "commitBox(result.library_commit" in PAGE


def test_download_goes_through_the_app_when_it_hosts_the_page():
    body = PAGE.split("async function downloadBundle(text, filename)")[1].split("\n}\n")[0]
    assert "window.webkit?.messageHandlers?.captn" in body
    assert 'app.postMessage({ type: "save-file", filename, text })' in body
    assert body.index("save-file") < body.index("new Blob([text]")
    assert 'path ? "Saved to " + path + "." : ""' in body and '"Downloading " + filename + "."' in body
    assert "status.textContent = await downloadBundle(text, result.filename);" in PAGE


def test_escape_cannot_close_the_import_while_it_runs():
    assert 'if (e.key === "Escape" && !state.share?.busy) closeShare();' in PAGE
    assert "const controls = [fileInput, text, target, preview, confirm, cancel];" in PAGE
    assert "s.busy = true;" in PAGE


def test_late_export_reply_is_ignored_after_another_share_dialog():
    assert "state.shareSeq = (state.shareSeq || 0) + 1" in PAGE
    body = PAGE.split("async function openExport(")[1].split("function previewBlock")[0]
    assert "const seq = state.shareSeq || 0" in body
    assert body.count("seq !== (state.shareSeq || 0)") == 2
    assert body.index("if (seq !== (state.shareSeq || 0)) return;") < body.index("shareFrame(")
