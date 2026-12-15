import { useNetInfo } from '@react-native-community/netinfo';

export function useOffline() {
  return useNetInfo().isConnected === false;
}
