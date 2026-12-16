import { productColors } from '@onbusiness/design-tokens';
import { type ComponentRef, useEffect, useMemo, useRef, useState } from 'react';
import {
  Animated,
  Image,
  Keyboard,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  TextInput,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import Ionicons from '@expo/vector-icons/Ionicons';
import { INDIAN_STATES_AND_UTS, type LocalSellerPreferences } from '@onbusiness/shared-types';
import { cleanLabel, directorySize, normal, suggest } from '../directory';
import { Welcome, Counts } from './Tour';
import { useContext } from 'react';
import { picks } from '../products';
import { saveSupplies } from '../storage';
import { useReducedMotion, useTheme } from '../theme';
import { AppButton, AppText, Banner } from './ui';

const illustrations = [
  require('../../assets/supply/geo.webp'),
  require('../../assets/supply/cert.webp'),
  require('../../assets/supply/rocket.webp'),
];
const panel = [
  'What do you supply?',
  'Where can you deliver?',
  'Registered as an MSE?',
  'DPIIT-recognised startup?',
];
const hints = [
  'Choose a picture or type your own product or service.',
  'Pick all the states and union territories you serve. You can narrow it down by city before a bid check.',
  'Is your business registered as a micro or small enterprise? We’ll check each bid for MSE terms.',
  'We’ll check whether each bid allows a startup exemption for turnover or experience.',
];
export function ProductTile({
  name,
  onPress,
  checked,
}: {
  name: string;
  onPress: () => void;
  checked?: boolean;
}) {
  const counts = useContext(Counts);
  const pic = picks.find((p) => p.name === name);
  const { colors } = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={name}
      accessibilityState={{ selected: checked }}
      aria-pressed={checked}
      onPress={onPress}
      style={({ pressed }) => ({ gap: 6, opacity: pressed ? 0.75 : 1 })}
    >
      <View
        style={{
          aspectRatio: 1.03,
          backgroundColor: pic?.color ?? productColors.custom,
          borderRadius: 20,
          borderWidth: 2,
          borderColor: checked ? productColors.selected : 'transparent',
          justifyContent: 'center',
          alignItems: 'center',
        }}
      >
        {pic ? (
          <Image source={pic.image} style={{ width: '85%', height: '83%' }} resizeMode="contain" />
        ) : (
          <Image
            source={illustrations[1]}
            resizeMode="contain"
            style={{ width: '83%', height: '82%' }}
          />
        )}
        {checked && (
          <View
            style={{
              position: 'absolute',
              right: 3,
              bottom: 3,
              borderWidth: 2,
              borderRadius: 22,
              backgroundColor: productColors.selected,
              borderColor: 'white',
            }}
          >
            <Ionicons name="checkmark" size={18} color="white" />
          </View>
        )}
      </View>
      <AppText
        variant="callout"
        numberOfLines={3}
        style={{ textAlign: 'center', fontWeight: '600', color: colors.textPrimary }}
      >
        {name}
      </AppText>
      <AppText
        tone="secondary"
        style={{ fontSize: 12.5, marginTop: -5, textAlign: 'center', lineHeight: 16 }}
      >
        {pic
          ? counts[name] === undefined
            ? ''
            : counts[name].toLocaleString('en-IN') + (counts[name] === 1 ? ' tender' : ' tenders')
          : 'Your item'}
      </AppText>
    </Pressable>
  );
}

export function SupplySetup({
  existing,
  profile,
  onDone,
}: {
  existing: string[] | null;
  profile: LocalSellerPreferences;
  onDone: (names: string[]) => void;
}) {
  const { colors } = useTheme();
  const [step, setStep] = useState(existing === null ? -1 : 0);
  const [products, setProducts] = useState(existing || []);
  const [states, setStates] = useState(profile.service_states);
  const [mse, setMse] = useState(profile.mse);
  const [startup, setStartup] = useState(profile.dpiit_startup);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const scroller = useRef<ComponentRef<typeof ScrollView>>(null);
  const reduce = useReducedMotion();
  const opacity = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    scroller.current?.scrollTo({ y: 0, animated: false });
    if (reduce) {
      opacity.setValue(1);
      return;
    }
    opacity.setValue(0.52);
    const a = Animated.timing(opacity, {
      toValue: 1,
      duration: 250,
      useNativeDriver: Platform.OS !== 'web',
    });
    a.start();
    return () => a.stop();
  }, [step, reduce, opacity]);
  const clean = cleanLabel(text);
  const q = normal(text);
  const matches = useMemo(() => (step === 0 ? suggest(q) : []), [step, q]);
  const has = (name: string) => products.some((n) => normal(n) === normal(name));
  const toggle = (name: string) => {
    setProducts(
      has(name) ? products.filter((n) => normal(n) !== normal(name)) : [...products, name],
    );
    setText('');
    Keyboard.dismiss();
    scroller.current?.scrollTo({ y: 0, animated: false });
  };
  const canAdd = clean.length >= 2 && !has(clean);
  const selected = step === 2 ? mse : startup;
  const open = (index: number) => {
    setText('');
    setStep(index);
    Keyboard.dismiss();
  };
  const save = async (skip: boolean) => {
    if (busy) return;
    if (skip && existing !== null) {
      onDone(existing);
      return;
    }
    setBusy(true);
    setError(false);
    try {
      await saveSupplies(
        skip ? [] : products,
        skip ? undefined : { ...profile, service_states: states, mse, dpiit_startup: startup },
      );
      onDone(skip ? [] : products);
    } catch {
      setError(true);
      setBusy(false);
    }
  };
  const next = () => {
    if (step === 0 && canAdd) setProducts([...products, clean]);
    if (step === 3) void save(false);
    else open(step + 1);
  };
  const option = (
    name: string,
    checked: boolean,
    action: () => void,
    id?: string,
    detail?: string,
  ) => (
    <Pressable
      key={name}
      testID={id}
      accessibilityRole="button"
      accessibilityLabel={name}
      accessibilityState={{ selected: checked }}
      aria-pressed={checked}
      onPress={action}
      style={({ pressed }) => ({
        minHeight: 55,
        padding: 12,
        flexDirection: 'row',
        alignItems: 'center',
        gap: 10,
        borderWidth: 1,
        borderRadius: 17,
        borderColor: checked || id === 'custom-add' ? colors.primary : 'transparent',
        borderBottomColor: checked || id === 'custom-add' ? colors.primary : colors.border,
        backgroundColor:
          checked || pressed || id === 'custom-add' ? colors.primarySubtle : colors.background,
      })}
    >
      <View style={{ flex: 1 }}>
        <AppText variant="label">{name}</AppText>
        {detail && (
          <AppText variant="caption" tone="secondary">
            {detail}
          </AppText>
        )}
      </View>
      <Ionicons
        name={checked ? 'checkmark-circle' : step === 0 ? 'add-circle-outline' : 'ellipse-outline'}
        size={23}
        color={checked ? colors.primary : colors.textSecondary}
      />
    </Pressable>
  );
  const chips = step ? states : [];
  const showPicks = picks.filter((x) => !q || normal(x.name + ' ' + x.aliases).includes(q));
  const tiles = q
    ? showPicks.map((p) => p.name)
    : [...products, ...picks.filter((p) => !has(p.name)).map((p) => p.name)];
  if (step < 0)
    return (
      <SafeAreaView style={{ flex: 1, backgroundColor: colors.background }}>
        <Welcome start={() => open(0)} skip={() => void save(true)} />
        {error && (
          <Banner tone="danger" message="Could not save on this device. Please try again." />
        )}
      </SafeAreaView>
    );
  const local = INDIAN_STATES_AND_UTS.filter((s) => normal(s).includes(q));
  return (
    <SafeAreaView style={{ flex: 1, backgroundColor: colors.background }}>
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={{ flex: 1, width: '100%', maxWidth: 600, alignSelf: 'center' }}
      >
        <View style={{ paddingHorizontal: 18, gap: 8, flexDirection: 'row', alignItems: 'center' }}>
          <Pressable
            accessibilityLabel="Previous step"
            accessibilityRole="button"
            onPress={() => (step === 0 && existing !== null ? onDone(existing) : open(step - 1))}
            style={{ width: 44, height: 48, justifyContent: 'center' }}
          >
            <Ionicons name="arrow-back" size={23} color={colors.textPrimary} />
          </Pressable>
          <AppText
            style={{
              fontSize: 17,
              fontWeight: '600',
              textAlign: 'center',
              flex: 1,
              letterSpacing: -0.45,
            }}
          >
            {['Your products', 'Delivery areas', 'MSE registration', 'Startup exemption'][step]}
          </AppText>
          <AppButton
            label={existing === null ? (step === 0 ? 'Skip' : 'Finish later') : 'Cancel'}
            kind="ghost"
            disabled={busy}
            testID="supply-skip"
            onPress={() => void save(existing !== null || step === 0)}
          />
        </View>
        <View
          style={{
            flexDirection: 'row',
            marginHorizontal: 20,
            gap: 5,
            marginTop: 4,
            marginBottom: 6,
          }}
        >
          {panel.map((t, i) => (
            <View
              key={t}
              style={{
                height: 4,
                borderRadius: 5,
                flex: 1,
                backgroundColor: i <= step ? colors.primary : colors.border,
              }}
            />
          ))}
        </View>
        <ScrollView
          ref={scroller}
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{ padding: 20, paddingBottom: 36 }}
        >
          <Animated.View style={{ opacity, gap: 12 }}>
            {step >= 2 && (
              <View
                style={{
                  alignItems: 'center',
                  padding: 18,
                  borderRadius: 27,
                  backgroundColor: step === 2 ? productColors.certificate : productColors.startup,
                }}
              >
                <Image
                  style={{ width: 170, height: 155 }}
                  resizeMode="contain"
                  source={illustrations[step - 1]}
                />
              </View>
            )}
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
              <AppText
                variant="display"
                accessibilityRole="header"
                style={{
                  fontSize: 31,
                  lineHeight: 34,
                  fontWeight: '700',
                  letterSpacing: -1.6,
                  flex: 1,
                }}
              >
                {panel[step]!.slice(0, -1)}
                <AppText style={{ color: colors.primary, fontSize: 31, fontWeight: '700' }}>
                  ?
                </AppText>
              </AppText>
              {step === 1 && (
                <Image
                  source={illustrations[0]}
                  style={{ width: 66, height: 76 }}
                  resizeMode="contain"
                />
              )}
            </View>
            <AppText variant="callout" tone="secondary">
              {step === 0
                ? 'Pick a picture, search ' +
                  directorySize.toLocaleString('en-IN') +
                  ' GeM names or add your own.'
                : hints[step]}
            </AppText>
            {step < 2 ? (
              <>
                <View
                  style={{
                    flexDirection: 'row',
                    alignItems: 'center',
                    gap: 10,
                    paddingHorizontal: 14,
                    backgroundColor: colors.surface,
                    borderRadius: 26,
                    borderColor: q ? colors.primary : colors.border,
                    borderWidth: 1,
                  }}
                >
                  <Ionicons color={colors.textSecondary} size={20} name="search" />
                  <TextInput
                    value={text}
                    accessibilityLabel={step ? 'Search locations' : 'Find or add a product'}
                    testID={step ? 'supply-location' : 'supply-name'}
                    placeholder={
                      step ? 'Search state or union territory' : 'Search or add your own'
                    }
                    placeholderTextColor={colors.textSecondary}
                    maxLength={200}
                    onChangeText={setText}
                    onSubmitEditing={() => {
                      if (!step && canAdd) toggle(clean);
                    }}
                    autoCorrect={false}
                    returnKeyType={step ? 'search' : 'done'}
                    style={{ flex: 1, fontSize: 16, minHeight: 51, color: colors.textPrimary }}
                  />
                  {text !== '' && (
                    <Pressable
                      accessibilityLabel="Clear filter"
                      accessibilityRole="button"
                      style={{
                        width: 48,
                        height: 48,
                        alignItems: 'center',
                        justifyContent: 'center',
                      }}
                      onPress={() => setText('')}
                    >
                      <Ionicons name="close-circle" size={20} color={colors.textSecondary} />
                    </Pressable>
                  )}
                </View>
                {chips.length > 0 && (
                  <View style={{ flexDirection: 'row', gap: 7, flexWrap: 'wrap' }}>
                    {chips.map((name) => (
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={'Remove ' + name}
                        key={name}
                        onPress={() =>
                          step ? setStates(states.filter((s) => s !== name)) : toggle(name)
                        }
                        style={{
                          maxWidth: '100%',
                          backgroundColor: colors.primarySubtle,
                          paddingHorizontal: 12,
                          borderRadius: 20,
                          flexDirection: 'row',
                          alignItems: 'center',
                          minHeight: 48,
                          gap: 7,
                        }}
                      >
                        <AppText variant="caption" style={{ flexShrink: 1, fontWeight: '600' }}>
                          {name}
                        </AppText>
                        <Ionicons name="close" size={18} color={colors.primary} />
                      </Pressable>
                    ))}
                  </View>
                )}
                {step === 0 ? (
                  <>
                    {q && clean.length === 1 ? (
                      <AppText variant="caption" tone="secondary">
                        Type at least two characters to add a product.
                      </AppText>
                    ) : null}
                    {canAdd &&
                      option(
                        'Add “' + clean + '”',
                        false,
                        () => toggle(clean),
                        'custom-add',
                        'Use your exact wording',
                      )}
                    {tiles.length > 0 && (
                      <View
                        style={{
                          flexDirection: 'row',
                          flexWrap: 'wrap',
                          rowGap: 16,
                          justifyContent: 'flex-start',
                        }}
                      >
                        {tiles.map((name) => (
                          <View key={name} style={{ width: '33.33%', paddingHorizontal: 4 }}>
                            <ProductTile
                              name={name}
                              checked={has(name)}
                              onPress={() => toggle(name)}
                            />
                          </View>
                        ))}
                      </View>
                    )}
                    {matches.map((row) =>
                      option(
                        row.name,
                        has(row.name),
                        () => toggle(row.name),
                        undefined,
                        'GeM · ' + row.kind,
                      ),
                    )}
                  </>
                ) : (
                  <>
                    {!q && option('All India', !states.length, () => setStates([]), 'all-india')}
                    {local.map((name) =>
                      option(name, states.includes(name), () => {
                        setStates(
                          states.includes(name)
                            ? states.filter((s) => s !== name)
                            : [...states, name],
                        );
                        setText('');
                        Keyboard.dismiss();
                      }),
                    )}
                    {!local.length && (
                      <AppText tone="secondary">
                        No state found. Add city details with your bid check.
                      </AppText>
                    )}
                  </>
                )}
              </>
            ) : (
              <>
                {(['Yes', 'No', 'Not sure'] as const).map((label, index) => {
                  const v = index === 2 ? null : index === 0;
                  return option(
                    label,
                    selected === v,
                    () => (step === 2 ? setMse(v) : setStartup(v)),
                    'supply-' + step + '-' + index,
                  );
                })}
                <AppText variant="caption" tone="secondary">
                  Exemptions depend on the bid and supporting documents. You can edit your answer
                  later.
                </AppText>
              </>
            )}
            {error && (
              <Banner tone="danger" message="Could not save on this device. Please try again." />
            )}
          </Animated.View>
        </ScrollView>
        <View
          style={{
            paddingHorizontal: 20,
            paddingBottom: 14,
            paddingTop: 8,
            gap: 6,
            borderTopWidth: 1,
            borderColor: colors.border,
          }}
        >
          <AppButton
            kind="ink"
            testID="supply-next"
            icon="arrow-forward"
            style={{ borderRadius: 34, minHeight: 54 }}
            label={
              step === 3
                ? 'Show my tenders'
                : step === 0 && canAdd
                  ? 'Add and continue'
                  : step === 0 && products.length
                    ? 'Continue'
                    : step === 1 && !states.length
                      ? 'Continue with All India'
                      : step === 1 && states.length
                        ? 'Continue · ' + states.length + ' selected'
                        : 'Continue'
            }
            disabled={step === 0 && clean.length === 1}
            busy={busy}
            onPress={next}
          />
          {step === 0 && !q && (
            <AppText variant="caption" tone="secondary" style={{ textAlign: 'center' }}>
              {products.length
                ? products.length + ' selected · Change anytime'
                : 'Optional · You can add more later'}
            </AppText>
          )}
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
