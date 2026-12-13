import { readdirSync, readFileSync, statSync } from 'fs';
import { join } from 'path';
import { AccessibilityInfo, Animated } from 'react-native';
import * as ReactNative from 'react-native';
import { render } from '@testing-library/react-native';
import { renderRouter, screen } from 'expo-router/testing-library';
import { darkColors, lightColors } from '@onbusiness/design-tokens';
import { AppButton, Banner, ProgressBar } from '../src/components/ui';
import { installApi, resetDevice, searchResponse } from './helpers';

beforeEach(() => resetDevice());

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory()
      ? sourceFiles(path)
      : /\.(ts|tsx)$/.test(name)
        ? [path]
        : [];
  });
}

const ROOT = join(__dirname, '..');
const APP_SOURCES = [...sourceFiles(join(ROOT, 'app')), ...sourceFiles(join(ROOT, 'src'))];

describe('accessibility', () => {
  it('gives every button on the search flow a role and a spoken name', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(5, false));
    await renderRouter('./app', { initialUrl: '/results?q=RO' });
    await screen.findByTestId('results-count');
    const buttons = screen.getAllByRole('button');
    expect(buttons.length).toBeGreaterThan(5);
    for (const b of buttons) expect(b.props.accessibilityLabel).toBeTruthy();
  });

  it('uses touch targets of at least 48 dp for buttons', async () => {
    await render(<AppButton label="Search" onPress={() => undefined} testID="b" />);
    const style = [screen.getByTestId('b').props.style]
      .flat(3)
      .reduce((a, s) => ({ ...a, ...(s ?? {}) }), {});
    expect(style.minHeight).toBeGreaterThanOrEqual(48);
  });

  it('does not animate progress when reduce motion is on', async () => {
    jest.spyOn(AccessibilityInfo, 'isReduceMotionEnabled').mockResolvedValue(true);
    const timing = jest.spyOn(Animated, 'timing');
    const view = await render(<ProgressBar value={0.5} label="progress" />);
    expect(screen.getByLabelText('progress').props.accessibilityValue).toEqual({
      min: 0,
      max: 100,
      now: 50,
    });
    await view.rerender(<ProgressBar value={0.8} label="progress" />);
    expect(screen.getByLabelText('progress').props.accessibilityValue.now).toBe(80);
    expect(timing).not.toHaveBeenCalled();
    timing.mockRestore();
  });

  it('switches to dark-mode tokens', async () => {
    const scheme = jest.spyOn(ReactNative, 'useColorScheme').mockReturnValue('dark');
    await render(<Banner tone="danger" message="Blocked" testID="banner" />);
    expect(screen.getByTestId('banner').props.style.backgroundColor).toBe(darkColors.dangerSubtle);
    scheme.mockReturnValue('light');
    await render(<Banner tone="danger" message="Blocked" testID="banner-light" />);
    expect(screen.getByTestId('banner-light').props.style.backgroundColor).toBe(
      lightColors.dangerSubtle,
    );
    scheme.mockRestore();
  });
});

describe('source guards', () => {
  it('uses semantic tokens instead of hard-coded colors', () => {
    for (const file of APP_SOURCES) {
      expect({ file, hex: readFileSync(file, 'utf8').match(/['"]#[0-9a-fA-F]{3,8}['"]/g) }).toEqual(
        { file, hex: null },
      );
    }
  });

  it('never disables Dynamic Type or font scaling', () => {
    for (const file of APP_SOURCES)
      expect(readFileSync(file, 'utf8')).not.toMatch(
        /allowFontScaling=\{false\}|maxFontSizeMultiplier/,
      );
  });

  it('talks only to the FastAPI backend: no AWS, GeM, credentials or raw fetch', () => {
    for (const file of APP_SOURCES) {
      const text = readFileSync(file, 'utf8');
      expect({
        file,
        bad: text.match(/amazonaws\.com|AKIA[0-9A-Z]{16}|aws-sdk|@aws-sdk|gem\.gov\.in|\bfetch\(/g),
      }).toEqual({ file, bad: null });
    }
  });

  it('never logs to the console from app code', () => {
    for (const file of APP_SOURCES)
      expect(readFileSync(file, 'utf8')).not.toMatch(/console\.(log|info|warn|error)/);
  });
});
