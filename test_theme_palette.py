"""Contrast regression for the semantic desktop palette (no display required)."""
import re
import unittest
import widget_client as client
from web_styles import APP_CSS


def luminance(color):
    rgb = [int(color[i:i+2],16)/255 for i in (1,3,5)]
    rgb = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4 for channel in rgb]
    return sum(channel * weight for channel, weight in zip(rgb, (0.2126,0.7152,0.0722)))


def contrast(foreground, background):
    low, high = sorted((luminance(foreground),luminance(background)))
    return (high + 0.05) / (low + 0.05)


class ThemePaletteTest(unittest.TestCase):
    def test_text_and_semantic_status_contrast(self):
        for name, theme in client.THEMES.items():
            for background in ('bg', 'surface', 'surface_alt', 'hover'):
                for foreground in ('ink','muted'):
                    with self.subTest(theme=name, background=background, foreground=foreground):
                        self.assertGreaterEqual(contrast(theme[foreground],theme[background]),4.5)
            for status, ink in theme['state_fg'].items():
                for background in ('pill_bg','tint'):
                    with self.subTest(theme=name, status=status, background=background):
                        self.assertGreaterEqual(contrast(ink,theme[background][status]),4.5)

    def test_web_semantic_palette_contrast(self):
        palettes = {}
        for match in re.finditer(r'(?P<sel>:root|\[data-theme="dark"\])\s*\{(?P<block>.*?)\}', APP_CSS, re.S):
            palettes[match.group('sel')] = dict(re.findall(r'--([\w-]+):\s*(#[\da-fA-F]{6})', match.group('block')))
        surfaces = ('bg-app','bg-sidebar','bg-surface','bg-surface-subtle','bg-surface-hover','bg-surface-active')
        pairs = [(foreground, background) for foreground in ('text-primary','text-secondary','text-muted') for background in surfaces]
        pairs += [('text-inverse', key+'-solid') for key in ('accent','danger','success')]
        pairs += [(key+'-text',key+'-bg') for key in ('success','warning','danger','info','violet')]
        pairs += [('disabled-text','disabled-bg'),('accent','accent-soft')]
        self.assertIn(':root', palettes)
        self.assertIn('[data-theme="dark"]', palettes)
        for name, palette in palettes.items():
            for fg, bg in pairs:
                with self.subTest(theme=name, foreground=fg, background=bg):
                    self.assertGreaterEqual(contrast(palette[fg],palette[bg]),4.5)
        for surface in surfaces:
            self.assertNotEqual(palettes[':root'][surface],palettes['[data-theme="dark"]'][surface])

    def test_theme_surface_roles_actually_change(self):
        light, dark = client.THEMES['light'], client.THEMES['dark']
        for role in ('bg','surface','surface_alt','hover','border','trough','ink','muted','icon'):
            with self.subTest(role=role):
                self.assertNotEqual(light[role],dark[role])
        for status in light['state_fg']:
            self.assertIn(status,dark['state_fg'])
            self.assertNotEqual(light['state_fg'][status],dark['state_fg'][status])
            self.assertNotEqual(light['pill_bg'][status],dark['pill_bg'][status])


if __name__ == '__main__':
    unittest.main()
