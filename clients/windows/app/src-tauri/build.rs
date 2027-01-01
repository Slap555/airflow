fn main() {
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "connect_core",
                "core_status",
                "check_permissions",
                "disconnect_core",
                "settings_set",
                "key_set",
                "models_list",
                "overlay_view",
                "preview_overlay",
                "clear_overlay",
                "start_voice_preview",
                "set_voice_mode",
                "stop_voice_preview",
                "show_ask",
                "submit_text",
            ]),
        ),
    )
    .expect("build Airflow permissions");
}
