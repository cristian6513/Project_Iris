//! Camera and microphone in the desktop window (QA32).
//!
//! IRIS asks about the camera and the microphone itself: Permisos, «Preguntar»,
//! its own dialogs and the turn codes. WebView2's native bubble on top of that
//! was a second, confusing question, and it came back on every launch because
//! the launcher page lives on an ephemeral loopback port and WebView2 remembers
//! a decision per origin, port included.
//!
//! WebView2 reports a request from the workspace iframe (Core's `/face/`) with
//! the origin of the top-level document, this run's launcher page (Chromium's
//! permission delegation). A frame only gets that far when the launcher's own
//! `<iframe allow="camera; microphone">` delegates to it; Chromium refuses any
//! other frame before the event. Both were checked in WebView2 158, see
//! docs/audits/iris_permiso_webview2_claude_2026-12-01.md.
//!
//! So the only grant is camera or microphone for exactly
//! `http://127.0.0.1:<launcher port>` while this run's launcher is alive.
//! Every other origin and every other kind keeps WebView2's default.

/// Whether `uri`, the origin WebView2 reports, is this run's launcher page.
/// `launcher_port` is 0 until the controller announced its page and after it stopped.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn is_launcher_origin(uri: &str, launcher_port: u16) -> bool {
    if launcher_port == 0 {
        return false;
    }
    let Ok(url) = tauri::Url::parse(uri) else { return false };
    // The launcher URL is checked to be literal 127.0.0.1 (`is_local_url`), so
    // `localhost`, `[::1]` or any DNS name is never this page.
    url.scheme() == "http"
        && url.host_str() == Some("127.0.0.1")
        && url.port() == Some(launcher_port)
        && url.username().is_empty()
        && url.password().is_none()
}

#[cfg(windows)]
pub use windows_handler::install;

#[cfg(windows)]
mod windows_handler {
    use super::is_launcher_origin;
    use std::sync::{
        atomic::{AtomicU16, Ordering},
        Arc,
    };
    use webview2_com::{
        take_pwstr,
        Microsoft::Web::WebView2::Win32::{
            ICoreWebView2PermissionRequestedEventArgs3, COREWEBVIEW2_PERMISSION_KIND,
            COREWEBVIEW2_PERMISSION_KIND_CAMERA, COREWEBVIEW2_PERMISSION_KIND_MICROPHONE,
            COREWEBVIEW2_PERMISSION_STATE_ALLOW,
        },
        PermissionRequestedEventHandler,
    };
    use windows_core::{Interface, PWSTR};

    /// Answers camera and microphone requests of the launcher page; WebView2
    /// keeps deciding (and asking) for everything else.
    pub fn install(webview: &tauri::webview::PlatformWebview, launcher_port: Arc<AtomicU16>) -> windows_core::Result<()> {
        let handler = PermissionRequestedEventHandler::create(Box::new(move |_, args| {
            let Some(args) = args else { return Ok(()) };
            let mut kind = COREWEBVIEW2_PERMISSION_KIND::default();
            unsafe { args.PermissionKind(&mut kind)? };
            if kind != COREWEBVIEW2_PERMISSION_KIND_CAMERA && kind != COREWEBVIEW2_PERMISSION_KIND_MICROPHONE {
                return Ok(());
            }
            let mut uri = PWSTR::null();
            unsafe { args.Uri(&mut uri)? };
            if !is_launcher_origin(&take_pwstr(uri), launcher_port.load(Ordering::SeqCst)) {
                return Ok(());
            }
            // Decided per request, never stored: a grant saved in the WebView2
            // profile would outlive this run on a port another program may get.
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
    use super::is_launcher_origin;

    #[test]
    fn only_the_announced_launcher_origin_is_accepted() {
        // WebView2 reports the origin with a trailing slash; a full URL is the same origin.
        for uri in ["http://127.0.0.1:60149/", "http://127.0.0.1:60149", "http://127.0.0.1:60149/desktop/?x=1"] {
            assert!(is_launcher_origin(uri, 60149), "{uri}");
        }
    }

    #[test]
    fn other_ports_hosts_schemes_and_credentials_are_refused() {
        for uri in [
            "http://127.0.0.1:8765/",          // Core itself: WebView2 reports the top level instead.
            "http://127.0.0.1:60150/",         // Another local program.
            "http://127.0.0.1/",               // Port 80.
            "http://localhost:60149/",         // A name, not the literal launcher address.
            "http://[::1]:60149/",
            "http://127.0.0.2:60149/",
            "http://127.0.0.1.evil.test:60149/",
            "https://127.0.0.1:60149/",
            "ws://127.0.0.1:60149/",
            "http://user:secret@127.0.0.1:60149/",
            "http://user@127.0.0.1:60149/",
            "http://tauri.localhost/",         // Fallback page; it never needs the camera.
            "https://example.com/",
            "file:///C:/Windows",
            "null",
            "",
        ] {
            assert!(!is_launcher_origin(uri, 60149), "{uri}");
        }
    }

    #[test]
    fn nothing_is_accepted_before_the_launcher_announced_its_port_or_after_it_stopped() {
        assert!(!is_launcher_origin("http://127.0.0.1:60149/", 0));
        assert!(!is_launcher_origin("http://127.0.0.1:0/", 0));
    }
}
