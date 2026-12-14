//! Camera in the Companion window (QA32).
//!
//! The Companion opens the camera only after Core grants its lease (Capability
//! Center: Permisos, «Preguntar») and never asks for the microphone
//! (`COMPANION_CAMERA_CONSTRAINTS` has `audio: false`). WebView2's native
//! bubble on top of that is a second, confusing question, and a «Bloquear»
//! there stays saved and silently breaks the camera that IRIS allowed.
//!
//! The page is the bundled frontend that Tauri serves at `http://tauri.localhost`
//! (custom protocol, `useHttpsScheme` off). Tauri answers every request for that
//! host inside this webview, so no other page can have this origin. Only the
//! camera for exactly that origin is allowed; everything else keeps WebView2's
//! default. A development run (`devUrl`, 127.0.0.1:1420) still sees the bubble.

/// Whether `uri`, the origin WebView2 reports, is the Companion's bundled page.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn is_companion_origin(uri: &str) -> bool {
    let Ok(url) = tauri::Url::parse(uri) else { return false };
    url.scheme() == "http"
        && url.host_str() == Some("tauri.localhost")
        && url.port().is_none()
        && url.username().is_empty()
        && url.password().is_none()
}

#[cfg(windows)]
pub use windows_handler::install;

#[cfg(windows)]
mod windows_handler {
    use super::is_companion_origin;
    use webview2_com::{
        take_pwstr,
        Microsoft::Web::WebView2::Win32::{
            ICoreWebView2PermissionRequestedEventArgs3, COREWEBVIEW2_PERMISSION_KIND,
            COREWEBVIEW2_PERMISSION_KIND_CAMERA, COREWEBVIEW2_PERMISSION_STATE_ALLOW,
        },
        PermissionRequestedEventHandler,
    };
    use windows_core::{Interface, PWSTR};

    /// Answers camera requests of the Companion page; WebView2 keeps deciding
    /// (and asking) for everything else.
    pub fn install(webview: &tauri::webview::PlatformWebview) -> windows_core::Result<()> {
        let handler = PermissionRequestedEventHandler::create(Box::new(|_, args| {
            let Some(args) = args else { return Ok(()) };
            let mut kind = COREWEBVIEW2_PERMISSION_KIND::default();
            unsafe { args.PermissionKind(&mut kind)? };
            if kind != COREWEBVIEW2_PERMISSION_KIND_CAMERA {
                return Ok(());
            }
            let mut uri = PWSTR::null();
            unsafe { args.Uri(&mut uri)? };
            if !is_companion_origin(&take_pwstr(uri)) {
                return Ok(());
            }
            // Decided per request, never stored in the WebView2 profile.
            if let Ok(args) = args.cast::<ICoreWebView2PermissionRequestedEventArgs3>() {
                unsafe { args.SetSavesInProfile(false)? };
            }
            unsafe { args.SetState(COREWEBVIEW2_PERMISSION_STATE_ALLOW) }
        }));
        let mut token = 0;
        unsafe { webview.controller().CoreWebView2()?.add_PermissionRequested(&handler, &mut token) }
    }
}

#[cfg(test)]
mod tests {
    use super::is_companion_origin;

    #[test]
    fn only_the_bundled_tauri_page_is_accepted() {
        for uri in ["http://tauri.localhost/", "http://tauri.localhost", "http://tauri.localhost/face/companion/index.html"] {
            assert!(is_companion_origin(uri), "{uri}");
        }
    }

    #[test]
    fn other_origins_are_refused() {
        for uri in [
            "https://tauri.localhost/",
            "http://tauri.localhost:8080/",
            "http://evil.tauri.localhost/",
            "http://tauri.localhost.evil.test/",
            "http://user:secret@tauri.localhost/",
            "http://127.0.0.1:1420/",
            "http://127.0.0.1:8765/",
            "http://localhost/",
            "https://example.com/",
            "file:///C:/Windows",
            "null",
            "",
        ] {
            assert!(!is_companion_origin(uri), "{uri}");
        }
    }

    #[test]
    fn the_companion_window_keeps_the_http_tauri_localhost_origin() {
        // `useHttpsScheme` would move the page to https://tauri.localhost and the
        // handler would quietly stop answering (the bubble would come back).
        let config: serde_json::Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        let windows = config["app"]["windows"].as_array().unwrap();
        let companion = windows.iter().find(|w| w["label"] == "companion").unwrap();
        assert_eq!(companion["url"], "face/companion/index.html");
        assert!(companion["useHttpsScheme"].as_bool() != Some(true));
    }
}
