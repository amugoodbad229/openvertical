//! Lossless stills and streamed H.264. Keep at most one rendered frame on the host.
use std::{
    fs,
    io::Write,
    path::PathBuf,
    process::{Command, Stdio},
    time::{SystemTime, UNIX_EPOCH},
};

pub(crate) fn output(movie: bool) -> Result<PathBuf, String> {
    let home = std::env::var_os("USERPROFILE")
        .or_else(|| std::env::var_os("HOME"))
        .ok_or("Home folder unavailable")?;
    let folder = PathBuf::from(home).join("Pictures").join("OpenVertical");
    fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_nanos();
    Ok(folder.join(format!(
        "view-{stamp}.{}",
        if movie { "mp4" } else { "png" }
    )))
}
pub(crate) fn write(
    path: &std::path::Path,
    count: usize,
    mut frame: impl FnMut(usize) -> Option<(u32, u32, Vec<u8>)>,
) -> Result<(), String> {
    let (w, h, rgba) = frame(0).ok_or("No frame to save")?;
    let err = |e: std::io::Error| e.to_string();
    if count == 1 {
        let mut png = png::Encoder::new(fs::File::create_new(path).map_err(err)?, w, h);
        png.set_color(png::ColorType::Rgba);
        png.set_depth(png::BitDepth::Eight);
        let mut writer = png.write_header().map_err(|e| e.to_string())?;
        writer.write_image_data(&rgba).map_err(|e| e.to_string())?;
        return writer.finish().map_err(|e| e.to_string());
    }
    let mut cmd = Command::new("ffmpeg");
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000);
    }
    let mut child = cmd
        .args([
            "-v",
            "error",
            "-n",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            &format!("{w}x{h}"),
            "-framerate",
            "30",
            "-i",
            "pipe:0",
            "-vf",
            "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "16",
            "-movflags",
            "+faststart",
        ])
        .arg(path)
        .stdin(Stdio::piped())
        .spawn()
        .map_err(|e| format!("FFmpeg unavailable. {e}"))?;
    let result = (|| {
        let mut input = child.stdin.take().ok_or("No encoder input")?;
        input.write_all(&rgba).map_err(err)?;
        drop(rgba);
        for j in 1..count {
            let (width, height, data) = frame(j).ok_or("Missing frame")?;
            if (width, height) != (w, h) {
                return Err("Frame size changed".to_string());
            }
            input.write_all(&data).map_err(err)?;
        }
        Ok(())
    })();
    let status = child.wait().map_err(err)?;
    result?;
    if !status.success() {
        return Err(format!("FFmpeg exited with {status}"));
    }
    Ok(())
}
