use tauri::{
    menu::{Menu, MenuItemBuilder, PredefinedMenuItem, SubmenuBuilder},
    tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent},
    Listener, Manager, RunEvent, WindowEvent,
};
use tauri_plugin_opener::OpenerExt;

mod commands;

fn create_menu(app: &tauri::AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    let dawo_menu = SubmenuBuilder::new(app, "Dawo")
        .about(None)
        .separator()
        .item(&MenuItemBuilder::with_id("settings", "Settings").accelerator("CmdOrCtrl+,").build(app)?)
        .separator()
        .services()
        .separator()
        .hide()
        .hide_others()
        .show_all()
        .separator()
        .quit()
        .build()?;

    let file_menu = SubmenuBuilder::new(app, "File")
        .item(&MenuItemBuilder::with_id("new_chat", "New Chat").accelerator("CmdOrCtrl+N").build(app)?)
        .item(&MenuItemBuilder::with_id("import_csv", "Import CSV…").accelerator("CmdOrCtrl+I").build(app)?)
        .separator()
        .close_window()
        .build()?;

    let navigate_menu = SubmenuBuilder::new(app, "Navigate")
        .item(&MenuItemBuilder::with_id("nav_portfolio", "Portfolio").accelerator("CmdOrCtrl+1").build(app)?)
        .item(&MenuItemBuilder::with_id("nav_opportunities", "Opportunities").accelerator("CmdOrCtrl+2").build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("nav_search", "Search Symbol…").accelerator("CmdOrCtrl+K").build(app)?)
        .build()?;

    let view_menu = SubmenuBuilder::new(app, "View")
        .item(&MenuItemBuilder::with_id("toggle_copilot", "Toggle Ask Dawo Panel").accelerator("CmdOrCtrl+Shift+C").build(app)?)
        .item(&MenuItemBuilder::with_id("toggle_actions", "Toggle Actions Panel").accelerator("CmdOrCtrl+Shift+A").build(app)?)
        .separator()
        .item(&MenuItemBuilder::with_id("reload", "Reload").accelerator("CmdOrCtrl+R").build(app)?)
        .separator()
        .fullscreen()
        .build()?;

    let window_menu = SubmenuBuilder::new(app, "Window")
        .minimize()
        .maximize()
        .separator()
        .close_window()
        .build()?;

    let help_menu = SubmenuBuilder::new(app, "Help")
        .item(&MenuItemBuilder::with_id("help_support", "Dawo Support").build(app)?)
        .item(&MenuItemBuilder::with_id("help_privacy", "Privacy Policy").build(app)?)
        .build()?;

    let menu = Menu::with_items(
        app,
        &[
            &dawo_menu,
            &file_menu,
            &navigate_menu,
            &view_menu,
            &window_menu,
            &help_menu,
        ],
    )?;

    Ok(menu)
}

fn handle_menu_event(app: &tauri::AppHandle, event: tauri::menu::MenuEvent) {
    let id = event.id().as_ref();

    if let Some(window) = app.get_webview_window("main") {
        match id {
            "nav_portfolio" => {
                let _ = window.eval("window.location.hash = '#portfolio';");
            }
            "nav_opportunities" => {
                let _ = window.eval("window.location.hash = '#opportunities';");
            }
            "nav_search" => {
                let _ = window.eval(
                    "document.querySelector('[data-search-trigger]')?.click() || \
                     document.querySelector('input[placeholder*=\"Search\"]')?.focus();",
                );
            }
            "new_chat" => {
                let _ = window.eval(
                    "document.querySelector('[data-new-chat]')?.click();",
                );
            }
            "import_csv" => {
                let _ = window.eval(
                    "document.querySelector('[data-import-trigger]')?.click();",
                );
            }
            "settings" => {
                let _ = window.eval("window.location.hash = '#settings';");
            }
            "toggle_copilot" => {
                let _ = window.eval(
                    "document.querySelector('[data-toggle-copilot]')?.click();",
                );
            }
            "toggle_actions" => {
                let _ = window.eval(
                    "document.querySelector('[data-toggle-actions]')?.click();",
                );
            }
            "reload" => {
                let _ = window.eval("window.location.reload();");
            }
            "help_support" => {
                let _ = app.opener().open_url("https://dawo.ai/support", None::<&str>);
            }
            "help_privacy" => {
                let _ = app.opener().open_url("https://dawo.ai/privacy", None::<&str>);
            }
            _ => {}
        }
    }
}

fn setup_tray(app: &tauri::AppHandle) -> tauri::Result<()> {
    let tray_menu = Menu::with_items(
        app,
        &[
            &MenuItemBuilder::with_id("tray_open", "Open Dawo").build(app)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItemBuilder::with_id("tray_portfolio", "Portfolio").build(app)?,
            &MenuItemBuilder::with_id("tray_opportunities", "Opportunities").build(app)?,
            &MenuItemBuilder::with_id("tray_chat", "New Chat").build(app)?,
            &PredefinedMenuItem::separator(app)?,
            &MenuItemBuilder::with_id("tray_quit", "Quit Dawo").build(app)?,
        ],
    )?;

    TrayIconBuilder::new()
        .menu(&tray_menu)
        .tooltip("Dawo — Investment Research")
        .on_menu_event(|app, event| {
            let id = event.id().as_ref();
            match id {
                "tray_open" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                    }
                }
                "tray_portfolio" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                        let _ = window.eval("window.location.hash = '#portfolio';");
                    }
                }
                "tray_opportunities" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                        let _ = window.eval("window.location.hash = '#opportunities';");
                    }
                }
                "tray_chat" => {
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.show();
                        let _ = window.set_focus();
                        let _ = window.eval("document.querySelector('[data-new-chat]')?.click();");
                    }
                }
                "tray_quit" => {
                    app.exit(0);
                }
                _ => {}
            }
        })
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                let app = tray.app_handle();
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.show();
                    let _ = window.set_focus();
                }
            }
        })
        .build(app)?;

    Ok(())
}

fn sync_theme(window: &tauri::WebviewWindow) {
    let theme = window.theme().unwrap_or(tauri::Theme::Dark);
    let theme_val = match theme {
        tauri::Theme::Light => "light",
        tauri::Theme::Dark => "dark",
        _ => "dark",
    };
    let js = format!(
        "(() => {{ \
            const saved = localStorage.getItem('dawo_theme'); \
            if (!saved || saved === 'system') {{ \
                document.documentElement.dataset.theme = '{}'; \
            }} \
        }})()",
        theme_val
    );
    let _ = window.eval(&js);
}

fn handle_deep_link(app: &tauri::AppHandle, url: &str) {
    let hash = if let Some(symbol) = url.strip_prefix("dawo://symbol/") {
        format!("#symbol/{}", symbol.trim().to_uppercase())
    } else if url.starts_with("dawo://portfolio") {
        "#portfolio".to_string()
    } else if url.starts_with("dawo://opportunities") {
        "#opportunities".to_string()
    } else if url.starts_with("dawo://chat") {
        "#portfolio".to_string()
    } else {
        return;
    };

    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.set_focus();
        let js = format!("window.location.hash = '{}';", hash);
        let _ = window.eval(&js);
    }
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_window_state::Builder::default().build())
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_deep_link::init())
        .invoke_handler(tauri::generate_handler![
            commands::show_notification,
            commands::open_symbol_window,
        ])
        .setup(|app| {
            let handle = app.handle().clone();

            let menu = create_menu(&handle)?;
            app.set_menu(menu)?;
            app.on_menu_event(move |app, event| {
                handle_menu_event(app, event);
            });

            setup_tray(&handle)?;

            // Handle dawo:// deep links
            let deep_link_handle = handle.clone();
            app.listen("deep-link://new-url", move |event| {
                if let Some(urls) = event.payload().strip_prefix('"').and_then(|s| s.strip_suffix('"')) {
                    handle_deep_link(&deep_link_handle, urls);
                } else {
                    handle_deep_link(&deep_link_handle, event.payload());
                }
            });

            if let Some(window) = app.get_webview_window("main") {
                sync_theme(&window);

                let win = window.clone();
                window.on_window_event(move |event| {
                    if let WindowEvent::ThemeChanged(theme) = event {
                        let theme_val = match theme {
                            tauri::Theme::Light => "light",
                            tauri::Theme::Dark => "dark",
                            _ => "dark",
                        };
                        let js = format!(
                            "(() => {{ \
                                const saved = localStorage.getItem('dawo_theme'); \
                                if (!saved || saved === 'system') {{ \
                                    document.documentElement.dataset.theme = '{}'; \
                                }} \
                            }})()",
                            theme_val
                        );
                        let _ = win.eval(&js);
                    }
                });
            }

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            if let RunEvent::WindowEvent {
                label,
                event: WindowEvent::CloseRequested { api, .. },
                ..
            } = &event
            {
                if label == "main" {
                    api.prevent_close();
                    if let Some(window) = app.get_webview_window("main") {
                        let _ = window.hide();
                    }
                }
            }
        });
}
