@echo off
python -m PyInstaller --noconfirm --clean --onefile --console --name Skate3FlickTrickSpeedWebUI --add-data "native_animation_options.json;." "flick_trick_speed_webui.py"
