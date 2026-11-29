// Zigbee2MQTT external converter: Third Reality multi-function night light (3RSNL02043Z).
//
// Replaces Z2M's built-in definition (checked against zigbee-herdsman-converters 26.125.0), which:
//  - leaves out the built-in motion routine (switch, time, light threshold), the cooldown, warmth
//    and hue/saturation, all of which firmware v1.00.86 answers;
//  - reports "no motion" whenever the light reports one of those settings: it reads attribute 2 of
//    every 0xFC00 report, including the ones that don't have it;
//  - never reads brightness or colour, so a newly paired light looks like a plain switch.
//
// The routine switch is multistate input presentValue: 86 = on, 87 = off, same as the pinhole
// button (zigpy/zha-device-handlers issue 5662, tested there on v1.00.86). That issue also gives
// the time in seconds and the threshold in lux. Nobody has documented the cooldown.
//
// Install: docs/raspberry-pi.md, "Zigbee2MQTT converters". Once Z2M has all this built in, remove it.
const {Zcl} = require("zigbee-herdsman");
const fz = require("zigbee-herdsman-converters/converters/fromZigbee");
const exposes = require("zigbee-herdsman-converters/lib/exposes");
const m = require("zigbee-herdsman-converters/lib/modernExtend");

const CLUSTER = "r3Specialcluster";
const uint16 = (name, ID) => ({name, ID, type: Zcl.DataType.UINT16, write: true, max: 0xffff});

const motion = {
    cluster: CLUSTER,
    type: ["attributeReport"],
    convert: (model, msg) => {
        // Attribute 2 is the motion state. Reports of the settings don't carry it: say nothing then.
        if (msg.data[2] === undefined) return;
        return {occupancy: (msg.data[2] & 1) > 0};
    },
};

module.exports = {
    zigbeeModel: ["3RSNL02043Z"],
    model: "3RSNL02043Z",
    vendor: "Third Reality",
    description: "Zigbee multi-function night light",
    // Anything but 0.0.0 makes Z2M reconfigure lights that are already paired; bump it after
    // changing what's read or bound below.
    version: "1.0.0",
    ota: true,
    extend: [
        m.deviceAddCustomCluster(CLUSTER, {
            name: CLUSTER,
            ID: 0xfc00,
            manufacturerCode: 0x130d,
            attributes: {
                coldDownTime: uint16("coldDownTime", 0x0003),
                localRoutinTime: uint16("localRoutinTime", 0x0004),
                luxThreshold: uint16("luxThreshold", 0x0005),
            },
            commands: {},
            commandsResponse: {},
        }),
        m.light({colorTemp: {range: [153, 500]}, color: {modes: ["xy", "hs"], enhancedHue: false}}),
        m.illuminance(),
        m.forcePowerSource({powerSource: "Mains (single phase)"}),
        m.binary({
            name: "local_routine",
            label: "Built-in motion light",
            description: "The light turns itself on when it's dark and it sees motion, without the hub. Same as its pinhole button.",
            cluster: "genMultistateInput",
            attribute: "presentValue",
            valueOn: ["ON", 86],
            valueOff: ["OFF", 87],
            reporting: {min: 0, max: 900, change: 1},
            access: "ALL",
            entityCategory: "config",
        }),
        m.numeric({
            name: "local_routine_time",
            label: "Built-in motion light: stay on for",
            description: "How long after the last motion the built-in motion light turns off.",
            cluster: CLUSTER,
            attribute: "localRoutinTime",
            unit: "s",
            valueMin: 10,
            valueMax: 3600,
            valueStep: 1,
            access: "ALL",
            entityCategory: "config",
        }),
        m.numeric({
            name: "lux_threshold",
            label: "Built-in motion light: only when darker than",
            description: "The built-in motion light only turns on below this light level.",
            cluster: CLUSTER,
            attribute: "luxThreshold",
            unit: "lx",
            valueMin: 0,
            valueMax: 1000,
            valueStep: 1,
            access: "ALL",
            entityCategory: "config",
        }),
        m.numeric({
            name: "cooldown_time",
            label: "Cooldown",
            description: "Not documented by Third Reality, and the unit isn't known. It comes set to 20.",
            cluster: CLUSTER,
            attribute: "coldDownTime",
            valueMin: 0,
            valueMax: 65535,
            valueStep: 1,
            access: "ALL",
            entityCategory: "config",
        }),
    ],
    fromZigbee: [motion, fz.ias_occupancy_alarm_1_report],
    exposes: [exposes.presets.occupancy()],
    configure: async (device) => {
        // Publish everything once, so the hub knows straight away that this is a light.
        const endpoint = device.getEndpoint(1);
        await endpoint.read("genOnOff", ["onOff", "startUpOnOff"]);
        await endpoint.read("genLevelCtrl", ["currentLevel"]);
        await endpoint.read("lightingColorCtrl", ["colorMode", "currentX", "currentY", "currentHue", "currentSaturation", "colorTemperature"]);
        await endpoint.read("lightingColorCtrl", ["startUpColorTemperature", "options"]);
    },
};
