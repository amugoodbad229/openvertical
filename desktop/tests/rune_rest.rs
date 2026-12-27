//! Why `patches/rune-layout` exists: without it this panics in Rune's paint code.
//! Once it passes with the patch removed from Cargo.toml, delete the patch and this file.

use rune::runtime::{Env, Runtime};
use rune::{Cx, El, LoopSpec, el};

#[test]
fn a_shrunken_view_still_draws_after_coming_to_rest() {
    let view = |many: &bool, _: &mut Cx<bool>| -> El {
        let rows = if *many { 900 } else { 5 };
        // A menu built before the button it hangs on draws after it, so Rune keeps a paint order.
        // The loop redraws without rebuilding the view, as the ring around a working stage does.
        el().w_full().h_full()
            .child(el().key("menu").size(20.0, 20.0).above(format!("row-{many}-0"), 4.0))
            .children((0..rows).map(|i| el().key(format!("row-{many}-{i}")).size(4.0, 4.0)))
            .child(el().key("ring").size(20.0, 20.0).fill(rune::hex("#ffffff").unwrap()).looping(LoopSpec::opacity(1.0, 0.0, 0.3, 1.0)))
    };
    let mut app = Runtime::new(true, view, (400.0, 300.0), Env::new(false, 1.0));
    app.frame(0.0);
    app.update(|many, _| *many = false);
    for _ in 0..60 {
        app.frame(1.0 / 60.0);
    }
    app.core_mut().rest();
    for _ in 0..5 {
        app.frame(1.0 / 60.0);
    }
}
