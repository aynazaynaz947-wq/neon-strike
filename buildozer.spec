[app]
title = Neon Strike
package.name = neonstrike
package.domain = org.example
source.dir = .
source.include_exts = py
icon.filename = %(source.dir)s/icon.png
version = 1.0
requirements = python3,kivy,plyer
orientation = landscape
fullscreen = 1
android.permissions = CAMERA,INTERNET,ACCESS_NETWORK_STATE,READ_MEDIA_IMAGES,READ_EXTERNAL_STORAGE
android.archs = arm64-v8a, armeabi-v7a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
