"""
Copyright 2026 PyCAM contributors

This file is part of PyCAM.

PyCAM is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

PyCAM is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with PyCAM.  If not, see <http://www.gnu.org/licenses/>.


The Korean texts of the user interface.

Kivy brings a font for the latin alphabet only, so Korean would be drawn as a row of
empty boxes.  The texts below are therefore used only when a font that really contains
the Hangul syllables was found - on a phone that is the font of the system, on a desktop
computer one of the usual packages.  Without such a font the application stays English.
"""

import os

# the Korean fonts of the common Android versions and of a few Linux distributions
FONT_CANDIDATES = (
    "/system/fonts/NotoSansKR-Regular.otf",
    "/system/fonts/NotoSansCJK-Regular.ttc",
    "/system/fonts/NotoSansCJKkr-Regular.otf",
    "/system/fonts/SamsungKorean_v2.0.ttf",
    "/system/fonts/SamsungKorean.ttf",
    "/system/fonts/DroidSansFallback.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/Library/Fonts/AppleGothic.ttf",
    "C:\\\\Windows\\\\Fonts\\\\malgun.ttf",
)

TEXTS = {
    # the start screen
    "PyCAM 3D scanner": "PyCAM 3D 스캐너",
    "new scan": "새 스캔",
    "try it without a camera": "카메라 없이 체험하기",
    "quit": "종료",
    # the setup screen
    "capture setup": "촬영 설정",
    "Measure the distance and the height of the phone - they define the size of the model. "
    "The object size describes the volume that is searched.":
        "휴대폰까지의 거리와 높이를 재어 입력하세요 - 이 값이 모델의 크기를 정합니다. "
        "물체 크기는 탐색할 공간의 범위입니다.",
    "phone distance": "휴대폰 거리",
    "phone height": "휴대폰 높이",
    "object diameter": "물체 지름",
    "object height": "물체 높이",
    "field of view": "화각",
    "these values have to be positive numbers: {}": "다음 값은 0보다 커야 합니다: {}",
    "the phone looks down at {:.0f} degrees": "휴대폰이 {:.0f}도 아래를 내려다봅니다",
    "the phone looks down at {:.0f} degrees - lower it, otherwise a flat object comes out "
    "far too thick":
        "휴대폰이 {:.0f}도나 내려다봅니다 - 더 낮추세요. 납작한 물체의 두께가 크게 "
        "부풀려집니다",
    # the levels of detail
    "fast": "빠름",
    "normal": "보통",
    "fine": "정밀",
    "photos per turn": "한 바퀴 사진 수",
    "detail": "정밀도",
    "colors (texture)": "색상 (텍스처)",
    "on": "켜기",
    "off": "끄기",
    "start": "시작",
    "back": "뒤로",
    "please check the setup": "설정을 확인하세요",
    # the capture screen
    "reference photo (empty turntable)": "기준 사진 (빈 배경)",
    "reference photo stored": "기준 사진 저장됨",
    "skip the reference photo": "기준 사진 건너뛰기",
    "take photo": "사진 찍기",
    "undo": "되돌리기",
    "check outline": "윤곽 확인",
    "build 3D model": "3D 모델 만들기",
    "cancel": "취소",
    "no image": "사진을 찍을 수 없습니다",
    "recognized outline": "인식된 윤곽",
    "close": "닫기",
    "check failed": "확인 실패",
    "turn the image": "화면 회전",
    "The camera cannot be used:\n{}\n\nCheck whether this app is allowed to use the "
    "camera in the settings of the phone.  'Try it without a camera' on the start screen "
    "works in any case.":
        "카메라를 쓸 수 없습니다:\n{}\n\n휴대폰 설정에서 이 앱의 카메라 권한을 "
        "확인하세요. 시작 화면의 '카메라 없이 체험하기'는 언제든 됩니다.",
    # what the live preview says about the recognized outline
    "measured height (optional)": "실측 높이 (선택)",
    "the phone looks down at {:.0f} degrees - the measured height cuts the extra "
    "{:.0f} mm off the top":
        "폰이 {:.0f}° 내려다봅니다 - 실측 높이로 윗부분 약 {:.0f} mm를 잘라냅니다",
    "the phone looks down at {:.0f} degrees - the model comes out about {:.0f} mm too "
    "tall; lower the phone to the middle of the object":
        "폰이 {:.0f}° 내려다봅니다 - 모델이 약 {:.0f} mm 높게 나옵니다. 폰을 물체 중앙 "
        "높이로 낮추세요",
    "the phone looks down at {:.0f} degrees (about {:.0f} mm too tall)":
        "폰이 {:.0f}° 내려다봅니다 (약 {:.0f} mm 높게 나옴)",
    "ready to print - {:.1f} cm3 of material": "출력 가능 - 재료 {:.1f} cm3",
    "not ready to print: {}": "출력 불가: {}",
    "the reference photo does not fit these photos - take it again":
        "기준 사진이 지금 사진과 맞지 않습니다 - 다시 찍으세요",
    "no object was found - use a background with more contrast":
        "물체를 찾지 못했습니다 - 배경과 대비가 큰 곳에 놓으세요",
    "almost the whole photo is marked - the background is not uniform":
        "사진 거의 전체가 인식됐습니다 - 배경이 고르지 않습니다",
    "the marked area reaches the edge of the photo - the background is being taken for "
    "the object, or the object does not fit into the picture":
        "인식 영역이 사진 가장자리에 닿습니다 - 배경이 물체로 잡혔거나 물체가 화면을 "
        "벗어났습니다",
    "the marked area is scattered instead of being one solid shape - the background is "
    "not uniform enough":
        "인식 영역이 한 덩어리가 아니라 흩어져 있습니다 - 배경이 고르지 않습니다",
    "the marked area is not in the middle - aim the camera at the object":
        "인식 영역이 가운데가 아닙니다 - 물체를 화면 가운데에 두세요",
    "the object fills only {:.0f}% of the photo - move the phone closer, otherwise the "
    "model stays coarse":
        "물체가 사진의 {:.0f}%만 차지합니다 - 휴대폰을 더 가까이 가져가세요",
    "the marked area is used for the model ({:.0f}% of the photo)":
        "표시된 영역으로 모델을 만듭니다 (사진의 {:.0f}%)",
    # the result screen
    "one finger turns the model, two move it, pinch to zoom, double tap puts it back":
        "한 손가락: 회전 · 두 손가락: 이동 · 오므리기/벌리기: 확대 · 두 번 탭: 원위치",
    "building the model": "모델 만드는 중",
    "the model is ready": "모델 완성",
    "save STL": "STL 저장",
    "send for printing": "출력 업체로 보내기",
    "sending is not possible": "보낼 수 없습니다",
    "This phone did not offer any application for the file. The model is saved - send it "
    "from the file manager.":
        "이 휴대폰에서 파일을 받을 수 있는 앱을 찾지 못했습니다. 모델은 저장되었으니 파일 "
        "관리자에서 보내 주세요.",
    "back to the photos": "사진으로 돌아가기",
    "saved": "저장됨",
    "the model could not be built": "모델을 만들지 못했습니다",
    "save to": "저장 위치",
    "saving failed": "저장 실패",
    "starting": "시작하는 중",
    "the surface is closed and ready for machining": "표면이 닫혀 있어 가공에 바로 쓸 수 있습니다",
    "Copy the STL file to your computer to use it with PyCAM.":
        "PyCAM에서 쓰려면 STL 파일을 컴퓨터로 옮기세요.",
    "photo {} of {}": "사진 {} / {}",
    "build 3D model (at least 6 photos)": "3D 모델 만들기 (사진 6장 이상 필요)",
    "how it works": "스캔하는 법",
    "without a reference photo": "기준 사진 없이 진행",
    "Take the reference photo of the empty background first - it is what tells the object "
    "from everything behind it.":
        "먼저 물체를 치우고 빈 배경을 찍으세요. 이 사진이 물체와 배경을 구분하는 기준입니다.",
    "Put the object in the middle and take the first photo.":
        "물체를 가운데에 놓고 첫 사진을 찍으세요.",
    "Turn the table by {:.0f} degrees and take the next photo. Do not move the phone.":
        "턴테이블을 {:.0f}도 돌리고 다음 사진을 찍으세요. 휴대폰은 움직이지 마세요.",
    "The turn is complete - build the model now.":
        "한 바퀴를 다 돌았습니다 - 이제 모델을 만드세요.",
    "The object is then told from the background by its color alone. That only works in "
    "front of an evenly colored surface - a sheet of paper behind and below the object. "
    "On a desk with cables, tools or a patterned surface the scan will fail.":
        "그러면 색만으로 물체와 배경을 구분합니다. 물체 뒤와 아래에 흰 종이를 깐 것처럼 "
        "배경색이 고를 때만 됩니다. 케이블이나 공구가 널린 책상 위에서는 스캔이 실패합니다.",
    "HELP_TEXT": """스캔하는 법

1. 턴테이블(접시, 회전 받침, 케이크 스탠드) 한가운데에 물체를 올립니다.
2. 물체 뒤와 아래에 흰 종이를 깝니다.
3. 휴대폰을 움직이지 않게 고정하고, 물체를 20~40도쯤 내려다보게 둡니다.
4. 먼저 물체를 치우고 빈 배경을 한 장 찍습니다 ("기준 사진").
5. 물체를 다시 놓고 사진을 찍은 뒤, 테이블을 한 칸씩 돌리며 한 바퀴를 채웁니다.
6. 모델을 만들고 STL 파일로 저장합니다.

중요: 휴대폰은 그대로 두고 물체만 돌려야 합니다.

결과는 물체의 "시각적 외곽"입니다. 컵 안쪽처럼 윤곽에 한 번도 드러나지 않는 홈은
메워집니다.
""",
    # the destinations of the finished model
    "scan folder": "이번 스캔 폴더",
    "all scans": "스캔 전체 폴더",
    "Downloads": "다운로드",
    "Documents": "문서",
}


# the warnings of the reconstruction, which is a part of PyCAM and speaks English
WARNINGS = (
    (r"^no object was detected in '(.*)'$",
     "'{}' 에서 물체를 찾지 못했습니다"),
    (r"^the silhouette covers almost the whole photo '(.*)' - check the background "
     r"separation$",
     "'{}' 에서는 윤곽이 사진 거의 전체를 덮습니다 - 배경이 물체로 인식되고 있습니다"),
    (r"^the object touches the border of '(.*)' - parts of it may be missing$",
     "'{}' 에서 물체가 사진 가장자리에 닿습니다 - 일부가 빠질 수 있습니다"),
    (r"^the surface is not closed - a printer cannot tell inside from outside$",
     "표면이 닫혀 있지 않습니다 - 프린터가 안과 밖을 구분할 수 없습니다"),
    (r"^the surface is turned inside out$", "표면이 뒤집혀 있습니다"),
    (r"^the model consists of (\d+) separate pieces$", "모델이 {}개로 떨어져 있습니다"),
    (r"^(\d+) % of the model is thinner than ([0-9.]+) mm and will not come out$",
     "모델의 {}%가 {} mm보다 얇아서 출력되지 않습니다"),
    (r"^the model is bigger than the printer \((.*)\)$",
     "모델이 프린터 출력 범위({})보다 큽니다"),
    (r"^cut ([0-9.]+) mm off the top: a camera above the object cannot cut it off by "
     r"itself$",
     "윗부분 {} mm를 잘라냈습니다 - 위에서 내려다본 카메라는 스스로 잘라낼 수 없습니다"),
    (r"^(\d+) % of the model is thinner than ([0-9.]+) mm - a printer cannot make those "
     r"places$",
     "모델의 {}%가 {} mm보다 얇습니다 - 프린터가 만들 수 없는 부분입니다"),
    (r"^made the model printable: (.*)$", "출력용으로 보정했습니다: {}"),
    (r"^moved the photos by up to (\d+) pixels onto the turntable, which explains (\d+) % "
     r"of the silhouettes instead of (\d+) %$",
     "사진을 최대 {}픽셀 옮겨 회전대 기준으로 맞췄습니다 - 윤곽 설명률 {}% (이전 {}%)"),
    (r"^the model uses only (\d+) % of the search volume \(it measures (.*)\) - entering "
     r"the real size of the object makes the model much finer$",
     "모델이 탐색 영역의 {}% 만 사용합니다 (크기 {}) - 물체의 실제 크기를 입력하면 "
     "훨씬 세밀해집니다"),
    (r"^the object does not sit still in the photos \((\d+) % of its height up and down, "
     r"(\d+) % sideways\) - keep the phone in one place and turn the object without "
     r"pushing it$",
     "사진마다 물체 위치가 흔들립니다 (위아래 {}%, 좌우 {}%) - 폰을 한 자리에 두고 "
     "물체만 밀지 말고 돌리세요"),
    (r"^ignoring (\d+) photo\(s\) whose silhouette does not fit to the others: (.*)$",
     "윤곽이 다른 사진들과 맞지 않는 사진 {}장을 제외했습니다: {}"),
    (r"^the silhouettes differ a lot in size - the separation of object and background is "
     r"unreliable$",
     "윤곽 크기가 사진마다 크게 다릅니다 - 물체와 배경 구분이 불안정합니다"),
    (r"^none of the separation methods found a convincing object - .*$",
     "어떤 방식으로도 물체를 제대로 찾지 못했습니다 - 배경을 단색으로 바꾸고 "
     "빈 배경 기준 사진을 찍으세요"),
    (r"^(\d+) of (\d+) photos were ignored, since no object was detected$",
     "물체를 찾지 못해 사진 {}장(전체 {}장)을 제외했습니다"),
    (r"^the camera seems to be aimed at (\d+) mm above the turntable instead of (\d+) mm "
     r"- .*$",
     "카메라가 바닥에서 {} mm 지점을 겨냥한 것으로 보입니다 (설정값 {} mm)"),
    (r"^the assumed capture setup explains only (\d+) % of the silhouettes - .*$",
     "입력한 촬영 설정이 윤곽의 {} %만 설명합니다 - 거리·높이·화각을 확인하세요"),
    (r"^the model reaches the border of the search volume \((.*)\) - .*$",
     "모델이 탐색 범위의 경계에 닿았습니다 ({}) - 물체 지름이나 높이를 키우세요"),
    (r"^more than half of the search volume is filled - .*$",
     "탐색 범위의 절반 이상이 채워졌습니다 - 윤곽이 너무 크거나 거리 설정이 틀렸습니다"),
    (r"^the surface of the model is not completely closed - .*$",
     "모델 표면이 완전히 닫히지 않았습니다 - 정밀도를 조금 바꾸면 대개 해결됩니다"),
    (r"^the reference photo has a different size than the photos - it is ignored$",
     "기준 사진의 크기가 다른 사진들과 달라서 무시했습니다"),
    (r"^no texture was built, since the photos are not available here$",
     "사진을 쓸 수 없어 텍스처를 만들지 못했습니다"),
)


def warning(message):
    """ return the Korean version of a warning of the reconstruction """
    if not _KOREAN:
        return message
    import re
    for pattern, replacement in WARNINGS:
        found = re.match(pattern, message.strip())
        if found:
            return replacement.format(*found.groups())
    return message


def korean_font():
    """ return the path of a font that can draw Hangul, or None

    The known places are tried first; after that the font directory of the phone is
    searched, because the manufacturers name their fonts differently.
    """
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            return path
    for directory in ("/system/fonts", "/system/fonts/korean"):
        if not os.path.isdir(directory):
            continue
        names = sorted(os.listdir(directory))
        for hint in ("korean", "cjk", "kr-", "-kr", "nanum", "gothic"):
            for name in names:
                lower = name.lower()
                if (hint in lower) and lower.endswith((".ttf", ".otf", ".ttc")):
                    if "bold" in lower or "italic" in lower:
                        continue
                    return os.path.join(directory, name)
    return None


def _bold_variant(font):
    """ return the bold face belonging to a font (or the font itself) """
    for regular, heavy in (("-Regular", "-Bold"), ("Gothic.ttf", "GothicBold.ttf"),
                           ("_v2.0.ttf", "Bold_v2.0.ttf")):
        if regular in font:
            candidate = font.replace(regular, heavy)
            if os.path.isfile(candidate):
                return candidate
    return font


def install(font=None):
    """ use the given font for the whole user interface

    @returns: True if the interface can be shown in Korean
    """
    global _KOREAN
    font = font or korean_font()
    _KOREAN = False
    if not font:
        return False
    bold = _bold_variant(font)
    try:
        from kivy.core.text import LabelBase
        # registering under the name of the default font replaces it everywhere; without
        # a bold face of its own Kivy would draw the headlines with a blurred fallback
        LabelBase.register(name="Roboto", fn_regular=font, fn_bold=bold,
                           fn_italic=font, fn_bolditalic=bold)
    except Exception:
        return False
    _KOREAN = True
    return True


_KOREAN = False


def is_korean():
    return _KOREAN


def _(text):
    """ return the Korean version of a text, as long as it can be drawn """
    if not _KOREAN:
        return text
    return TEXTS.get(text, text)
