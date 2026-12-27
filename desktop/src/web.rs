//! Interactive plots and animations, shown inside the window by the system's own web view.
//! The service sends these files sandboxed, so a page an agent wrote cannot call it.

use crate::App;
use rune::{El, NativeView, el};

#[derive(Default)]
pub struct Page {
    slot: NativeView,
    /// The page this machine could not show, so it is offered to the browser instead.
    failed: Option<String>,
    /// The room it has, and the size the web view was last given.
    pub size: [f32; 2],
    #[cfg(any(windows, target_os = "macos"))]
    given: [f32; 2],
    #[cfg(any(windows, target_os = "macos"))]
    shown: Option<(String, String, wry::WebView)>,
}

impl Page {
    /// None when only the browser can show it.
    pub fn view(&self, url: &str) -> Option<El> {
        let works = cfg!(any(windows, target_os = "macos")) && self.failed.as_deref() != Some(url);
        works.then(|| el().w_full().h_full().on_layout(|s: &mut App, [_, _, w, h]| s.page.size = [w, h]).native_view(&self.slot))
    }

    /// Shows `(address, version)`, or lets the web view go. False while the window is not ready for it yet.
    #[cfg(any(windows, target_os = "macos"))]
    pub fn show(&mut self, wanted: Option<(String, String)>) -> bool {
        let Some((url, version)) = wanted else {
            self.shown = None;
            return true;
        };
        if let Some((_, _, page)) = self.shown.as_ref().filter(|_| self.given != self.size) {
            self.given = self.size;
            let _ = page.set_bounds(room(self.size));
        }
        if self.shown.as_ref().is_some_and(|(u, v, _)| *u == url && *v == version) || self.failed.as_ref() == Some(&url) {
            return true;
        }
        if let Some((_, _, page)) = &self.shown {
            let done = page.load_url(&url).is_ok();
            if done {
                let (_, _, page) = self.shown.take().unwrap();
                self.shown = Some((url, version, page));
                return true;
            }
        }
        if !self.slot.in_window() || self.size[0] < 1.0 {
            return false;
        }
        let mut place = wry::WebContext::new(Some(crate::api::home().join(".openvertical/webview")));
        let page = wry::WebViewBuilder::new_with_web_context(&mut place)
            .with_url(&url)
            .with_bounds(room(self.size))
            .with_focused(false)
            .with_background_color((10, 10, 11, 255))
            .with_navigation_handler(|to| to.starts_with(crate::api::base()) || to.starts_with("blob:")) // blob: a plot saved as a picture
            .with_new_window_req_handler(|_, _| wry::NewWindowResponse::Deny)
            .build_as_child(&self.slot);
        match page {
            Ok(page) => (self.shown, self.given) = (Some((url, version, page)), self.size),
            Err(_) => self.failed = Some(url),
        }
        true
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    pub fn show(&mut self, _: Option<(String, String)>) -> bool {
        true
    }
}

#[cfg(any(windows, target_os = "macos"))]
fn room([w, h]: [f32; 2]) -> wry::Rect {
    wry::Rect { position: wry::dpi::LogicalPosition::new(0.0, 0.0).into(), size: wry::dpi::LogicalSize::new(w, h).into() }
}
