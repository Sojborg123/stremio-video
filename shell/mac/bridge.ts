// Use the playback and navigation parts of the Mac port.
import { setupMediaCapabilitiesBridge } from './bridge/mediaCapabilitiesBridge';
import { setupTransparencyBridge } from './bridge/transparencyBridge';
import { setupVideoBridge, ensureBridgeVideo } from './bridge/videoBridge';
import { setupKeyboardNavigationFix } from './navigation/keyboardNavFix';

setupKeyboardNavigationFix();
setupMediaCapabilitiesBridge();
setupTransparencyBridge();
setupVideoBridge();
for (const event of ['DOMContentLoaded', 'hashchange', 'popstate']) {
    window.addEventListener(event, () => ensureBridgeVideo());
}
