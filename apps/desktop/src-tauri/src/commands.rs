use tauri::Manager;

#[tauri::command]
pub async fn show_notification(
    app: tauri::AppHandle,
    title: String,
    body: String,
) -> Result<(), String> {
    use tauri_plugin_notification::NotificationExt;
    app.notification()
        .builder()
        .title(&title)
        .body(&body)
        .show()
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub async fn open_symbol_window(
    app: tauri::AppHandle,
    symbol: String,
) -> Result<(), String> {
    let label = format!("symbol-{}", symbol.to_lowercase());
    let url = format!("https://www.dawo.ai/#symbol/{}", symbol.to_uppercase());

    if let Some(existing) = app.get_webview_window(&label) {
        let _ = existing.set_focus();
        return Ok(());
    }

    tauri::WebviewWindowBuilder::new(
        &app,
        &label,
        tauri::WebviewUrl::External(url.parse().unwrap()),
    )
    .title(format!("{} — Dawo", symbol.to_uppercase()))
    .inner_size(1200.0, 800.0)
    .min_inner_size(800.0, 600.0)
    .center()
    .build()
    .map_err(|e| e.to_string())?;

    Ok(())
}
