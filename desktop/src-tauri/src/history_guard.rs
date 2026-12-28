//! The desktop window has no «back» (2026-12-26).
//!
//! `Iris.exe` opens on its own splash («Iniciando Iris…») and then moves to the
//! launcher page. That leaves the splash in WebView2's history, so the side
//! button of a mouse, Alt+Left or a keyboard's Back key returned to it: nothing
//! leaves the splash a second time, and Iris went on answering through the
//! speakers behind a window that said «Iniciando Iris…». Inside the workspace
//! iframe the same button swapped the room for the wizard behind the launcher's
//! back.
//!
//! No page of IRIS uses the history, so every back or forward is cancelled, in
//! the window and in its frames. Links, reloads and `navigate` are not touched.

/// Whether the window may open its own splash again: only while the launcher page
/// is not running yet (or any more), or to show an error on it.
pub fn splash_allowed(launcher_port: u16, has_error: bool) -> bool {
    launcher_port == 0 || has_error
}

#[cfg(windows)]
pub use windows_handler::install;

#[cfg(windows)]
mod windows_handler {
    use webview2_com::{
        Microsoft::Web::WebView2::Win32::{
            ICoreWebView2NavigationStartingEventArgs, ICoreWebView2NavigationStartingEventArgs3,
            COREWEBVIEW2_NAVIGATION_KIND, COREWEBVIEW2_NAVIGATION_KIND_BACK_OR_FORWARD,
        },
        NavigationStartingEventHandler,
    };
    use windows_core::Interface;

    fn cancel_history(args: Option<ICoreWebView2NavigationStartingEventArgs>) -> windows_core::Result<()> {
        // WebView2 older than 1.0.1905 does not say the kind; `splash_allowed` still covers the splash.
        let Some(args) = args.and_then(|args| args.cast::<ICoreWebView2NavigationStartingEventArgs3>().ok()) else {
            return Ok(());
        };
        let mut kind = COREWEBVIEW2_NAVIGATION_KIND::default();
        unsafe { args.NavigationKind(&mut kind)? };
        if kind == COREWEBVIEW2_NAVIGATION_KIND_BACK_OR_FORWARD {
            unsafe { args.SetCancel(true)? };
        }
        Ok(())
    }

    pub fn install(webview: &tauri::webview::PlatformWebview) -> windows_core::Result<()> {
        let core = unsafe { webview.controller().CoreWebView2()? };
        // WebView2 uses one handler type for the window and for its frames.
        let handler = NavigationStartingEventHandler::create(Box::new(|_, args| cancel_history(args)));
        let mut token = 0;
        unsafe {
            core.add_NavigationStarting(&handler, &mut token)?;
            core.add_FrameNavigationStarting(&handler, &mut token)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::splash_allowed;

    #[test]
    fn the_splash_is_for_starting_and_for_errors_only() {
        assert!(splash_allowed(0, false)); // Starting: the launcher page is not there yet.
        assert!(splash_allowed(60149, true)); // The controller stopped: the splash says why.
        assert!(splash_allowed(0, true));
        assert!(!splash_allowed(60149, false)); // Iris is open: this can only be «back».
    }
}
