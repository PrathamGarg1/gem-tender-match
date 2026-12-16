import { Alert, Platform } from 'react-native';
import * as WebBrowser from 'expo-web-browser';
import { isDocumentUrl } from '@onbusiness/shared-types';
export function openUrl(url: string) {
  if (!isDocumentUrl(url, __DEV__ || Platform.OS === 'web')) {
    Alert.alert('Unable to open document', 'This link is not a recognised GeM document address.');
    return;
  }
  void WebBrowser.openBrowserAsync(url).catch(() =>
    Alert.alert('Unable to open document', 'Check your connection and try again.'),
  );
}
