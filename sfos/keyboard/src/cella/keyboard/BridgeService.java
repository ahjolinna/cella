// SPDX-License-Identifier: GPL-3.0-or-later
package cella.keyboard;

import android.content.res.Configuration;
import android.graphics.Color;
import android.inputmethodservice.InputMethodService;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Display;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.SurroundingText;

/**
 * An input method without keys: the Sailfish OS keyboard types for it.
 *
 * The text field's kind and contents go to cella's host service, which opens the
 * Sailfish keyboard through maliit-server; its text and keys come back here and
 * go to the field. The input view is an empty strip as tall as the Sailfish
 * keyboard, so apps make room for it as they would for any keyboard.
 */
public final class BridgeService extends InputMethodService implements HostLink.Keyboard {
    // Qt::InputMethodHint, which Maliit takes as it is.
    private static final int IMH_HIDDEN_TEXT = 0x1;
    private static final int IMH_SENSITIVE_DATA = 0x2;
    private static final int IMH_NO_AUTO_UPPERCASE = 0x4;
    private static final int IMH_NO_PREDICTIVE_TEXT = 0x40;
    private static final int IMH_MULTI_LINE = 0x400;
    private static final int IMH_DIGITS_ONLY = 0x10000;
    private static final int IMH_FORMATTED_NUMBERS_ONLY = 0x20000;
    private static final int IMH_DIALABLE_CHARACTERS_ONLY = 0x100000;
    private static final int IMH_EMAIL_CHARACTERS_ONLY = 0x200000;
    private static final int IMH_URL_CHARACTERS_ONLY = 0x400000;

    // Qt::EnterKeyType
    private static final int ENTER_DEFAULT = 0;
    private static final int ENTER_RETURN = 1;
    private static final int ENTER_DONE = 2;
    private static final int ENTER_GO = 3;
    private static final int ENTER_SEND = 4;
    private static final int ENTER_SEARCH = 5;
    private static final int ENTER_NEXT = 6;
    private static final int ENTER_PREVIOUS = 7;

    // QEvent::Type
    private static final int KEY_PRESS = 6;
    private static final int KEY_RELEASE = 7;

    // Qt::KeyboardModifier
    private static final int QT_SHIFT = 0x02000000;
    private static final int QT_CONTROL = 0x04000000;
    private static final int QT_ALT = 0x08000000;
    private static final int QT_META = 0x10000000;

    // Qt::Key
    private static final int QT_KEY_RETURN = 0x01000004;
    private static final int QT_KEY_ENTER = 0x01000005;

    /** How much text around the cursor the keyboard gets, each way. */
    private static final int SURROUNDING = 256;

    private final HostLink host = new HostLink(this);
    private View strip;
    /** The Sailfish keyboard's height in pixels, 0 while it is hidden. */
    private int keyboardHeight;
    private EditorInfo editor;
    private int selectionStart = -1;
    private int selectionEnd = -1;
    private int composingStart = -1;
    /** Where the surrounding text sent to the host starts in the field. */
    private int surroundingOffset;
    private boolean enterIsAction;

    @Override
    public boolean onEvaluateFullscreenMode() {
        // Never Android's landscape "extract" editor: the Sailfish keyboard covers the field otherwise.
        return false;
    }

    @Override
    public boolean onEvaluateInputViewShown() {
        // Also with a hardware keyboard attached (cella's own input devices count as one).
        return true;
    }

    @Override
    public View onCreateInputView() {
        strip = new View(this) {
            @Override
            protected void onMeasure(int widthSpec, int heightSpec) {
                setMeasuredDimension(MeasureSpec.getSize(widthSpec), keyboardHeight);
            }
        };
        strip.setBackgroundColor(Color.TRANSPARENT);
        return strip;
    }

    @Override
    public void onComputeInsets(Insets outInsets) {
        super.onComputeInsets(outInsets);
        // The Sailfish keyboard covers the strip and takes its touches; Android takes none there.
        outInsets.touchableInsets = Insets.TOUCHABLE_INSETS_REGION;
        outInsets.touchableRegion.setEmpty();
    }

    @Override
    public void onStartInput(EditorInfo attribute, boolean restarting) {
        super.onStartInput(attribute, restarting);
        editor = attribute;
        selectionStart = attribute.initialSelStart;
        selectionEnd = attribute.initialSelEnd;
        composingStart = -1;
        int type = attribute.inputType;
        enterIsAction = (type & InputType.TYPE_TEXT_FLAG_MULTI_LINE) == 0
                && (attribute.imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) == 0
                && actionOf(attribute) != EditorInfo.IME_ACTION_NONE;
        if (type == InputType.TYPE_NULL) {
            return;  // not a text field (a terminal, a game): nothing for the keyboard
        }
        Surrounding s = surrounding();
        host.focusIn(hints(attribute), enterKeyType(attribute), s.text, s.cursor, s.anchor, rotation());
    }

    @Override
    public void onStartInputView(EditorInfo info, boolean restarting) {
        super.onStartInputView(info, restarting);
        if (!host.available()) {
            // No cella session to open the Sailfish keyboard: Android's own keyboard types instead.
            switchToNextInputMethod(false);
            return;
        }
        host.show();
    }

    @Override
    public void onFinishInputView(boolean finishingInput) {
        host.hide();
        super.onFinishInputView(finishingInput);
    }

    @Override
    public void onFinishInput() {
        host.focusOut();
        editor = null;
        super.onFinishInput();
    }

    @Override
    public void onUpdateSelection(int oldSelStart, int oldSelEnd, int newSelStart, int newSelEnd,
                                  int candidatesStart, int candidatesEnd) {
        super.onUpdateSelection(oldSelStart, oldSelEnd, newSelStart, newSelEnd,
                candidatesStart, candidatesEnd);
        selectionStart = newSelStart;
        selectionEnd = newSelEnd;
        composingStart = candidatesStart;
        sendUpdate();
    }

    @Override
    public void onConfigurationChanged(Configuration newConfig) {
        super.onConfigurationChanged(newConfig);
        sendUpdate();  // a rotation turns the Sailfish keyboard too
    }

    private void sendUpdate() {
        if (editor == null || editor.inputType == InputType.TYPE_NULL) {
            return;
        }
        Surrounding s = surrounding();
        host.update(s.text, s.cursor, s.anchor, rotation());
    }

    // What the Sailfish keyboard does

    @Override
    public void commit(String text, int replaceStart, int replaceLength, int cursorPos) {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) {
            return;
        }
        // Maliit counts replaceStart from the preedit, or from the cursor without one.
        int base = composingStart >= 0 ? composingStart : Math.min(selectionStart, selectionEnd);
        ic.beginBatchEdit();
        if (replaceLength > 0 && base >= 0) {
            ic.setComposingRegion(base + replaceStart, base + replaceStart + replaceLength);
        }
        ic.commitText(text, 1);
        if (cursorPos >= 0 && cursorPos != text.length() && base >= 0) {
            int start = replaceLength > 0 ? base + replaceStart : base;
            ic.setSelection(start + cursorPos, start + cursorPos);
        }
        ic.endBatchEdit();
    }

    @Override
    public void preedit(String text, int cursorPos, int replaceStart, int replaceLength) {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) {
            return;
        }
        int base = composingStart >= 0 ? composingStart : Math.min(selectionStart, selectionEnd);
        ic.beginBatchEdit();
        if (replaceLength > 0 && base >= 0) {
            ic.setComposingRegion(base + replaceStart, base + replaceStart + replaceLength);
        }
        if (text.isEmpty()) {
            ic.commitText("", 1);
        } else {
            ic.setComposingText(text, 1);
        }
        ic.endBatchEdit();
    }

    @Override
    public void key(int type, int qtKey, int qtModifiers, String text) {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) {
            return;
        }
        boolean press = type == KEY_PRESS;
        if (!press && type != KEY_RELEASE) {
            return;
        }
        if (qtKey == QT_KEY_RETURN || qtKey == QT_KEY_ENTER) {
            if (enterIsAction) {
                if (press) {
                    ic.performEditorAction(actionOf(editor));
                }
                return;
            }
        }
        int meta = meta(qtModifiers);
        int code = specialKeyCode(qtKey);
        if (code == KeyEvent.KEYCODE_UNKNOWN) {
            boolean shortcut = (meta & (KeyEvent.META_CTRL_ON | KeyEvent.META_ALT_ON
                    | KeyEvent.META_META_ON)) != 0;
            code = shortcut ? characterKeyCode(qtKey) : KeyEvent.KEYCODE_UNKNOWN;
            if (code == KeyEvent.KEYCODE_UNKNOWN) {
                // A character: its text, as the Sailfish keyboard meant it.
                if (press && !text.isEmpty()) {
                    ic.commitText(text, 1);
                }
                return;
            }
        }
        long now = SystemClock.uptimeMillis();
        ic.sendKeyEvent(new KeyEvent(now, now, press ? KeyEvent.ACTION_DOWN : KeyEvent.ACTION_UP,
                code, 0, meta));
    }

    @Override
    public void setSelection(int start, int length) {
        InputConnection ic = getCurrentInputConnection();
        if (ic != null) {
            ic.setSelection(surroundingOffset + start, surroundingOffset + start + length);
        }
    }

    @Override
    public void hideRequested() {
        // The keyboard was swiped away: Android's input method goes too.
        requestHideSelf(0);
    }

    @Override
    public void area(int x, int y, int width, int height) {
        // cella's Android display is the host screen at the same size, so no scaling. The
        // area is in the screen's own orientation: the keyboard's thickness is its short side.
        int thickness = width > 0 && height > 0 ? Math.min(width, height) : 0;
        if (thickness != keyboardHeight) {
            keyboardHeight = thickness;
            if (strip != null) {
                strip.requestLayout();
            }
        }
    }

    @Override
    public String selection() {
        InputConnection ic = getCurrentInputConnection();
        CharSequence text = ic == null ? null : ic.getSelectedText(0);
        return text == null || text.length() == 0 ? null : text.toString();
    }

    // The text field, in Qt's terms

    private static final class Surrounding {
        String text = "";
        int cursor;
        int anchor;
    }

    private Surrounding surrounding() {
        Surrounding s = new Surrounding();
        InputConnection ic = getCurrentInputConnection();
        surroundingOffset = 0;
        if (ic == null || isHidden(editor)) {
            return s;  // a password: the keyboard gets none of it
        }
        SurroundingText found = ic.getSurroundingText(SURROUNDING, SURROUNDING, 0);
        if (found == null) {
            return s;
        }
        s.text = found.getText().toString();
        surroundingOffset = found.getOffset();
        // Android's selection end is where the cursor is; its start is the anchor.
        s.anchor = Math.max(0, found.getSelectionStart());
        s.cursor = Math.max(0, found.getSelectionEnd());
        return s;
    }

    private static boolean isHidden(EditorInfo info) {
        if (info == null) {
            return false;
        }
        int type = info.inputType;
        int variation = type & InputType.TYPE_MASK_VARIATION;
        switch (type & InputType.TYPE_MASK_CLASS) {
            case InputType.TYPE_CLASS_TEXT:
                return variation == InputType.TYPE_TEXT_VARIATION_PASSWORD
                        || variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                        || variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD;
            case InputType.TYPE_CLASS_NUMBER:
                return variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD;
            default:
                return false;
        }
    }

    private static int hints(EditorInfo info) {
        int type = info.inputType;
        int variation = type & InputType.TYPE_MASK_VARIATION;
        int hints = 0;
        switch (type & InputType.TYPE_MASK_CLASS) {
            case InputType.TYPE_CLASS_NUMBER:
                hints |= (type & (InputType.TYPE_NUMBER_FLAG_DECIMAL | InputType.TYPE_NUMBER_FLAG_SIGNED)) != 0
                        ? IMH_FORMATTED_NUMBERS_ONLY : IMH_DIGITS_ONLY;
                hints |= IMH_NO_PREDICTIVE_TEXT | IMH_NO_AUTO_UPPERCASE;
                break;
            case InputType.TYPE_CLASS_PHONE:
                hints |= IMH_DIALABLE_CHARACTERS_ONLY | IMH_NO_PREDICTIVE_TEXT | IMH_NO_AUTO_UPPERCASE;
                break;
            case InputType.TYPE_CLASS_DATETIME:
                hints |= IMH_FORMATTED_NUMBERS_ONLY | IMH_NO_PREDICTIVE_TEXT | IMH_NO_AUTO_UPPERCASE;
                break;
            case InputType.TYPE_CLASS_TEXT:
                if (variation == InputType.TYPE_TEXT_VARIATION_EMAIL_ADDRESS
                        || variation == InputType.TYPE_TEXT_VARIATION_WEB_EMAIL_ADDRESS) {
                    hints |= IMH_EMAIL_CHARACTERS_ONLY | IMH_NO_AUTO_UPPERCASE;
                } else if (variation == InputType.TYPE_TEXT_VARIATION_URI) {
                    hints |= IMH_URL_CHARACTERS_ONLY | IMH_NO_AUTO_UPPERCASE;
                }
                if ((type & (InputType.TYPE_TEXT_FLAG_CAP_SENTENCES | InputType.TYPE_TEXT_FLAG_CAP_WORDS
                        | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS)) == 0) {
                    hints |= IMH_NO_AUTO_UPPERCASE;
                }
                if ((type & InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS) != 0) {
                    hints |= IMH_NO_PREDICTIVE_TEXT;
                }
                if ((type & (InputType.TYPE_TEXT_FLAG_MULTI_LINE | InputType.TYPE_TEXT_FLAG_IME_MULTI_LINE)) != 0) {
                    hints |= IMH_MULTI_LINE;
                }
                break;
            default:
                break;
        }
        if (isHidden(info)) {
            hints |= IMH_HIDDEN_TEXT | IMH_SENSITIVE_DATA | IMH_NO_PREDICTIVE_TEXT | IMH_NO_AUTO_UPPERCASE;
        }
        return hints;
    }

    private static int actionOf(EditorInfo info) {
        return info == null ? EditorInfo.IME_ACTION_NONE : info.imeOptions & EditorInfo.IME_MASK_ACTION;
    }

    private static int enterKeyType(EditorInfo info) {
        if ((info.inputType & InputType.TYPE_TEXT_FLAG_MULTI_LINE) != 0
                || (info.imeOptions & EditorInfo.IME_FLAG_NO_ENTER_ACTION) != 0) {
            return ENTER_RETURN;
        }
        switch (actionOf(info)) {
            case EditorInfo.IME_ACTION_GO: return ENTER_GO;
            case EditorInfo.IME_ACTION_SEARCH: return ENTER_SEARCH;
            case EditorInfo.IME_ACTION_SEND: return ENTER_SEND;
            case EditorInfo.IME_ACTION_NEXT: return ENTER_NEXT;
            case EditorInfo.IME_ACTION_DONE: return ENTER_DONE;
            case EditorInfo.IME_ACTION_PREVIOUS: return ENTER_PREVIOUS;
            default: return ENTER_DEFAULT;
        }
    }

    private int rotation() {
        try {
            Display display = getDisplay();
            return display == null ? 0 : display.getRotation();
        } catch (UnsupportedOperationException e) {
            return 0;
        }
    }

    private static int meta(int qt) {
        int meta = 0;
        if ((qt & QT_SHIFT) != 0) meta |= KeyEvent.META_SHIFT_ON | KeyEvent.META_SHIFT_LEFT_ON;
        if ((qt & QT_CONTROL) != 0) meta |= KeyEvent.META_CTRL_ON | KeyEvent.META_CTRL_LEFT_ON;
        if ((qt & QT_ALT) != 0) meta |= KeyEvent.META_ALT_ON | KeyEvent.META_ALT_LEFT_ON;
        if ((qt & QT_META) != 0) meta |= KeyEvent.META_META_ON | KeyEvent.META_META_LEFT_ON;
        return meta;
    }

    /** Android's key code for a Qt::Key that is not a character, else KEYCODE_UNKNOWN. */
    private static int specialKeyCode(int qt) {
        switch (qt) {
            case 0x01000000: return KeyEvent.KEYCODE_ESCAPE;
            case 0x01000001: return KeyEvent.KEYCODE_TAB;
            case 0x01000003: return KeyEvent.KEYCODE_DEL;
            case QT_KEY_RETURN: return KeyEvent.KEYCODE_ENTER;
            case QT_KEY_ENTER: return KeyEvent.KEYCODE_NUMPAD_ENTER;
            case 0x01000006: return KeyEvent.KEYCODE_INSERT;
            case 0x01000007: return KeyEvent.KEYCODE_FORWARD_DEL;
            case 0x01000010: return KeyEvent.KEYCODE_MOVE_HOME;
            case 0x01000011: return KeyEvent.KEYCODE_MOVE_END;
            case 0x01000012: return KeyEvent.KEYCODE_DPAD_LEFT;
            case 0x01000013: return KeyEvent.KEYCODE_DPAD_UP;
            case 0x01000014: return KeyEvent.KEYCODE_DPAD_RIGHT;
            case 0x01000015: return KeyEvent.KEYCODE_DPAD_DOWN;
            case 0x01000016: return KeyEvent.KEYCODE_PAGE_UP;
            case 0x01000017: return KeyEvent.KEYCODE_PAGE_DOWN;
            default: return KeyEvent.KEYCODE_UNKNOWN;
        }
    }

    /** Android's key code for a letter, digit or space, for shortcuts such as Ctrl+C. */
    private static int characterKeyCode(int qt) {
        if (qt >= 'A' && qt <= 'Z') return KeyEvent.KEYCODE_A + (qt - 'A');
        if (qt >= '0' && qt <= '9') return KeyEvent.KEYCODE_0 + (qt - '0');
        if (qt == ' ') return KeyEvent.KEYCODE_SPACE;
        return KeyEvent.KEYCODE_UNKNOWN;
    }
}
