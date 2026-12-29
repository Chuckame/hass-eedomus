<?php
/**
 * Diagnostic script: shows every field the box gives to a script about a
 * peripheral, to find out whether one of them is its last radio communication.
 *
 * Read only: it changes nothing on the box.
 *
 * Usage: http://BOX_IP/script/?exec=probe_last_contact.php&periph_id=API_CODE
 * Documentation: https://doc.eedomus.com/view/Scripts
 *
 * @package hass-eedomus
 * @license MIT
 */

$periph_id = getArg('periph_id');

echo "== getValue ==\n";
foreach (getValue($periph_id, true) as $key => $value) {
    echo $key . ' = ' . $value . "\n";
}

echo "== getPeriphList ==\n";
foreach (getPeriphList(false, $periph_id) as $periph) {
    foreach ($periph as $key => $value) {
        echo $key . ' = ' . $value . "\n";
    }
    echo "--\n";
}
