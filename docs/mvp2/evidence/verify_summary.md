# MVP2 verification 20261212-030627

backend: Cosmos3 Reasoner NIM: nvidia/cosmos3-nano-reasoner · fake: False

requests: 324 · latency s: min 0.086 / median 0.261 / max 23.135 · total wall 407.2 s

## official_grounding (single, run 20261212-030631-52865a, 0.52 s) — official case grounding_2d prompt verbatim
### single: official_grounding_2d.png 624x416
- [G] load: **detected** n=1 0.515s [[218.0, 143.0, 483.0, 714.0]] 

## official_caption (single, run 20261212-030631-57aa47, 1.649 s) — official case image_caption verbatim
### single: official_robot_153.jpg 1280x720
- [Q] free: Caption the image in detail. → (answered, 1.646s) The image captures a detailed scene in a workshop or lab, viewed from a first-person perspective. In the foreground, two robotic arms with black and silver fingers are prominently displayed. These arms rest on a light tan wooden table. In the center of the table, there is a dark brown wooden box with a lid that is partially open.  ⏎  ⏎ In the background, a person dressed in black pants, a blue shirt, and a blue jacket stands to the left. Further back, a black office chair is visible, along with a black tripod positioned in front of a black desk. On the desk, there is a computer monitor and a red ball. The floor is a gray tile, and there are various objects scattered around, including a black and yellow tape measure on the floor and some black objects to the right of the table.

## grounding_niigata_road (single, run 20261212-030634-9dc5eb, 8.244 s)
### single: niigata_road.jpg 3648x2736
- [G] person: **detected** n=1 0.879s [[381.0, 651.0, 393.0, 668.0]] 
- [G] vehicle: **detected** n=1 0.813s [[301.0, 641.0, 313.0, 667.0]] 
- [G] two-wheeler (bicycle or motorcycle): **detected** n=1 1.002s [[342.0, 640.0, 355.0, 665.0]] 
- [G] traffic sign: **detected** n=8 4.59s [[220.0, 510.0, 257.0, 557.0], [220.0, 557.0, 256.0, 574.0], [338.0, 604.0, 346.0, 622.0], [371.0, 487.0, 411.0, 528.0], [885.0, 428.0, 911.0, 468.0], [885.0, 468.0, 911.0, 493.0]] … 
- [G] traffic light: **detected** n=1 0.911s [[326.0, 458.0, 344.0, 466.0]] 

## grounding_seattle_street (single, run 20261212-030644-2df85e, 6.731 s)
### single: seattle_street.jpg 2106x1407
- [G] person: **detected** n=1 0.979s [[79.0, 500.0, 94.0, 523.0]] 
- [G] vehicle: **detected** n=7 2.487s [[572.0, 457.0, 731.0, 626.0], [540.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 484.0, 452.0, 500.0], [462.0, 486.0, 472.0, 496.0]] … 
- [G] two-wheeler (bicycle or motorcycle): **detected** n=1 0.555s [[414.0, 612.0, 545.0, 687.0]] 
- [G] traffic sign: **detected** n=6 2.124s [[312.0, 416.0, 322.0, 444.0], [513.0, 469.0, 522.0, 482.0], [530.0, 462.0, 538.0, 471.0], [532.0, 469.0, 540.0, 480.0], [536.0, 462.0, 541.0, 470.0], [894.0, 400.0, 909.0, 455.0]] 
- [G] traffic light: **detected** n=1 0.507s [[452.0, 469.0, 455.0, 475.0]] 

## grounding_speed35 (single, run 20261212-030652-f84a2c, 4.995 s)
### single: speed35.jpg 2400x1600
- [G] person: **detected** n=1 1.116s [[106.0, 780.0, 119.0, 811.0]] 
- [G] vehicle: **detected** n=2 0.947s [[0.0, 774.0, 75.0, 916.0], [133.0, 765.0, 194.0, 831.0]] 
- [G] two-wheeler (bicycle or motorcycle): **none_detected** n=0 0.107s [] []
- [G] traffic sign: **detected** n=5 1.937s [[236.0, 405.0, 352.0, 472.0], [259.0, 529.0, 286.0, 592.0], [350.0, 606.0, 389.0, 622.0], [537.0, 81.0, 733.0, 434.0], [602.0, 435.0, 683.0, 614.0]] 
- [G] traffic light: **detected** n=2 0.818s [[14.0, 678.0, 21.0, 701.0], [21.0, 753.0, 26.0, 768.0]] 

## grounding_shibuya_crossing (single, run 20261212-030659-e40fda, 44.469 s)
### single: shibuya_crossing.jpg 4000x3000
- [G] person: **detected** n=2 4.882s [[0.0, 454.0, 894.0, 999.0], [937.0, 198.0, 978.0, 266.0]] 
- [G] vehicle: **detected** n=33 19.537s [[0.0, 508.0, 35.0, 521.0], [0.0, 523.0, 24.0, 546.0], [0.0, 547.0, 22.0, 568.0], [0.0, 643.0, 54.0, 695.0], [0.0, 768.0, 84.0, 841.0], [0.0, 839.0, 64.0, 892.0]] … 
- [G] two-wheeler (bicycle or motorcycle): **detected** n=1 1.06s [[671.0, 485.0, 693.0, 496.0]] 
- [G] traffic sign: **detected** n=31 17.335s [[34.0, 498.0, 41.0, 504.0], [103.0, 506.0, 115.0, 519.0], [103.0, 521.0, 110.0, 532.0], [108.0, 505.0, 118.0, 520.0], [109.0, 520.0, 115.0, 532.0], [113.0, 529.0, 119.0, 535.0]] … 
- [G] traffic light: **detected** n=2 1.492s [[678.0, 519.0, 684.0, 534.0], [773.0, 498.0, 780.0, 511.0]] 

## vqa_niigata_road (single, run 20261212-030747-7938f3, 13.741 s) — categories: lane_markings, road_markings, traffic_signs
### single: niigata_road.jpg 3648x2736
- [Q] lane.visible: Are the left and right ego-lane boundaries visible? → (answered, 1.594s) Yes, the left and right ego-lane boundaries are visible.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.252s) The left ego-lane boundary is solid.
- [Q] lane.right_type: Is the right ego-lane boundary solid or dashed? → (answered, 0.226s) The right ego-lane boundary is dashed.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.297s) The left and right ego-lane boundaries are not visible in this image.
- [Q] lane.degraded: Are there any faded, blurred, or missing lane markings? → (answered, 0.486s) Yes, there are faded, blurred, or missing lane markings. The white painted arrows on the road are faded and blurred.
- [Q] lane.gaps: Are there any unexpected gaps or discontinuities in the lane markings? → (answered, 0.298s) Yes, there is a noticeable gap or discontinuity in the lane markings.
- [Q] lane.left_range: How far ahead is the left ego-lane boundary visibly identifiable? → (answered, 0.416s) The left ego-lane boundary is visible in the distance, about 20 to 30 meters ahead.
- [Q] lane.left_offset: Estimate the lateral distance in meters from the ego vehicle center to the left ego-lane boundary. → (answered, 0.392s) The lateral distance from the ego vehicle center to the left ego-lane boundary is not visible in the image.
- [Q] lane.right_offset: Estimate the lateral distance in meters from the ego vehicle center to the right ego-lane boundary. → (answered, 0.391s) The lateral distance from the ego vehicle center to the right ego-lane boundary is not visible in the image.
- [Q] lane.left_profile: Estimate the lateral position of the left ego-lane boundary at 10, 20, and 30 meters ahead. → (answered, 1.192s) The left ego-lane boundary is visible in the image and continues straight ahead. Based on the visible road markings and the consistent lane width, the left ego-lane boundary is positioned roughly 2.5 to 3 meters from the left edge of the road at 10, 20, and 30 meters ahead.
- [Q] lane.width: Estimate the width of the ego lane in meters. → (answered, 0.203s) The ego lane is not visible.
- [Q] rsm.list: What road surface markings are visible in this image? → (answered, 0.273s) White directional arrows are painted on the road surface.
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.175s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stop_line: Is there a stop line ahead? → (answered, 0.156s) not visible
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.132s) Yes
- [Q] rsm.arrow_meaning: What do the visible directional arrows indicate? → (answered, 0.627s) Visible directional arrows on the road indicate the following: ⏎  ⏎ Left lane: straight ahead ⏎ Right lane: straight ahead and right turn ⏎  ⏎ These markings are painted directly on the road surface.
- [Q] rsm.text: Are there any numbers, letters, or symbols painted on the road surface? → (answered, 0.249s) Numbers, letters, or symbols are not visible on the road surface.
- [Q] rsm.degraded: Are any road surface markings faded, blurred, distorted, or partially missing? → (answered, 0.556s) Yes. The white painted road markings, including the crosswalk, lane dividers, and directional arrows, are visibly faded, blurred, and partially missing.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.651s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as a continuous white band across the road, with no visible separation between individual stripes.
- [Q] rsm.crosswalk_distance: Estimate the distance to the nearest pedestrian crosswalk in meters. → (answered, 0.202s) 2.7 meters
- [Q] rsm.stop_line_distance: Estimate the distance to the nearest stop line in meters. → (answered, 0.178s) 12.0
- [Q] sign.list: What traffic signs are visible in this image? → (answered, 1.503s) The following traffic signs are visible in the image: ⏎  ⏎ - A red circle with a white horizontal bar (no entry sign) ⏎ - A sign with Japanese characters below the no entry sign ⏎ - A yellow vertical pole with black and yellow stripes ⏎ - A yellow pole with a red light on top ⏎ - A white pole with a red light on top ⏎ - A white pole with a gray circle on top ⏎ - A white pole with a gray circle and a gray rectangle on top ⏎ - A white pole with a gray circle, a gray rectangle, and a gray rectangle on top
- [Q] sign.count: How many traffic signs are visible? → (answered, 0.132s) 6
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.156s) not visible
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.132s) not visible
- [Q] sign.stop: Is there a stop sign? → (answered, 0.134s) Yes
- [Q] sign.prohibited: Are there any signs indicating prohibited turns or directions? → (answered, 0.417s) A red circular sign with a white horizontal line across the middle is visible on a pole to the left of the street.
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.431s) Left side, mounted on a pole next to a no-entry sign: a white rectangular sign with black Japanese characters. ⏎  ⏎ Center, mounted on a pole: a yellow and black striped bollard. ⏎  ⏎ Right side, mounted on a pole: a white rectangular sign with black Japanese characters. ⏎  ⏎ Right side, mounted on a pole: a green banner with white Japanese characters. ⏎  ⏎ Right side, mounted on a pole: a green banner with white Japanese characters. ⏎  ⏎ Right side, mounted on a pole: a green banner with white Japanese characters.
- [Q] sign.clarity: Are the traffic signs clearly visible and identifiable? → (answered, 0.274s) The traffic signs are not clearly visible and identifiable.
- [Q] sign.artifacts: Are any traffic signs blurred, distorted, partially missing, or unreadable? → (answered, 0.133s) Yes
- [Q] sign.distance: Estimate the distance to the nearest visible traffic sign in meters. → (answered, 0.18s) 3.9

## vqa_seattle_street (single, run 20261212-030803-117e19, 5.6 s) — categories: vehicles, turn_signals, brake_lights, road_markings
### single: seattle_street.jpg 2106x1407
- [Q] veh.count: How many vehicles are visible? → (answered, 0.414s) There are 3 vehicles visible in the image: a silver car, a white SUV, and a black car.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.255s) The following vehicles are directly visible in the image: ⏎  ⏎ - Passenger cars ⏎ - A pickup truck
- [Q] veh.ego_lane_ahead: Is there a vehicle in the ego lane ahead? → (answered, 0.171s) The ego lane is clear of any vehicles.
- [Q] veh.distance: Estimate the distance to the nearest vehicle ahead in meters. → (answered, 0.211s) The nearest vehicle ahead is 5.73 meters away.
- [Q] veh.lane_position: Where is each nearby vehicle located relative to the ego lane? → (answered, 0.147s) The nearby vehicle is on the right side of the ego lane.
- [Q] veh.occluded: Are any vehicles partially occluded? → (answered, 0.105s) Yes
- [Q] veh.contours: Are the shapes and contours of the vehicles clearly visible? → (answered, 0.127s) Yes, the shapes and contours of the vehicles are clearly visible.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.19s) Yes, the license plate of the silver car is blurred.
- [Q] sig.visible: Are the turn signal lamps of the nearest vehicle clearly visible? → (answered, 0.191s) The left turn signal lamps of the nearest vehicle are not visible.
- [Q] sig.left_on: Is the left turn signal lamp of the nearest vehicle illuminated in this image? → (answered, 0.129s) not visible
- [Q] sig.right_on: Is the right turn signal lamp of the nearest vehicle illuminated in this image? → (answered, 0.129s) not visible
- [Q] sig.each_vehicle: For each nearby vehicle, describe the visible illumination state of its left and right turn signal lamps. → (answered, 0.172s) The left and right turn signal lamps of the nearby vehicle are not visible.
- [Q] brk.visible: Are the brake lights of the vehicle ahead clearly visible? → (answered, 0.127s) The brake lights of the vehicle ahead are not visible.
- [Q] brk.on: Do the brake lights of the vehicle ahead appear to be illuminated in this image? → (answered, 0.128s) The brake lights of the vehicle ahead are not illuminated.
- [Q] brk.chmsl: Is the center high-mounted stop lamp visible and illuminated? → (answered, 0.128s) not visible
- [Q] brk.vs_tail: Can the brake lights be distinguished from the tail lights? → (answered, 0.15s) The brake lights are not illuminated. The tail lights are not illuminated.
- [Q] rsm.list: What road surface markings are visible in this image? → (answered, 0.382s) The following road surface markings are visible in the image: ⏎  ⏎ - A bicycle symbol with two white lines above it. ⏎ - A bicycle symbol with a white arrow pointing to the right.
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.105s) not visible
- [Q] rsm.stop_line: Is there a stop line ahead? → (answered, 0.106s) not visible
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.296s) Yes. There are white directional arrows painted on the road surface, indicating a bicycle lane.
- [Q] rsm.arrow_meaning: What do the visible directional arrows indicate? → (answered, 0.552s) The visible directional arrows indicate: ⏎  ⏎ - A bicycle symbol with two arrows pointing to the right, indicating a bike lane or shared lane that goes to the right. ⏎ - A bicycle symbol with two arrows pointing to the left, indicating a bike lane or shared lane that goes to the left.
- [Q] rsm.text: Are there any numbers, letters, or symbols painted on the road surface? → (answered, 0.254s) The road surface has a white bicycle symbol and the word "BIKE" painted on it.
- [Q] rsm.degraded: Are any road surface markings faded, blurred, distorted, or partially missing? → (answered, 0.17s) The road surface markings are not faded, blurred, distorted, or partially missing.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.128s) The pedestrian crosswalk is not visible in the image.
- [Q] rsm.crosswalk_distance: Estimate the distance to the nearest pedestrian crosswalk in meters. → (answered, 0.212s) The nearest pedestrian crosswalk is 12.31 meters away.
- [Q] rsm.stop_line_distance: Estimate the distance to the nearest stop line in meters. → (answered, 0.234s) The nearest stop line is 22.44 meters away.

## vqa_speed35 (single, run 20261212-030810-7dfd4d, 7.068 s) — categories: traffic_signs, traffic_lights, vehicles
### single: speed35.jpg 2400x1600
- [Q] sign.list: What traffic signs are visible in this image? → (answered, 0.58s) Speed limit 35 ⏎ No parking ⏎ No parking with arrow pointing up ⏎ Siskiyou next signal
- [Q] sign.count: How many traffic signs are visible? → (answered, 0.495s) 7 ⏎  ⏎ Speed limit 35 ⏎ Siskiyou next signal ⏎ No parking ⏎ No left turn ⏎ Subway ⏎ Drive th ⏎ 72 ⏎ No U-turn
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.107s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.107s) 35
- [Q] sign.stop: Is there a stop sign? → (answered, 0.107s) No
- [Q] sign.prohibited: Are there any signs indicating prohibited turns or directions? → (answered, 0.107s) Not visible.
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.122s) The following traffic signs are visible in the image: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on no parking sign: illegible ⏎  ⏎ Sign on building: Large Pizza Now $5.55 ⏎  ⏎ Sign on sidewalk: 99 cents ⏎  ⏎ Sign on sidewalk: Big Gulp ⏎  ⏎ Subway sign: Subway Drive Thru ⏎  ⏎ Unreadable sign on building: unreadable
- [Q] sign.clarity: Are the traffic signs clearly visible and identifiable? → (answered, 0.409s) The traffic signs are clearly visible and identifiable. The signs show: ⏎  ⏎ Speed limit 35 ⏎ No parking ⏎ Siskiyou next signal ⏎ Subway drive thru
- [Q] sign.artifacts: Are any traffic signs blurred, distorted, partially missing, or unreadable? → (answered, 0.215s) The traffic signs in the image are legible and not blurred, distorted, partially missing, or unreadable.
- [Q] sign.distance: Estimate the distance to the nearest visible traffic sign in meters. → (answered, 0.129s) 1.9
- [Q] tl.visible: Are there any traffic lights visible in this image? → (answered, 0.301s) Yes, there are traffic lights visible in the image. They are located in the distance on the left side of the street. The lights are green.
- [Q] tl.count: How many traffic lights are visible? → (answered, 0.107s) not visible
- [Q] tl.colors: What is the visible color of each traffic light? → (answered, 0.194s) The visible color of each traffic light is green.
- [Q] tl.arrows: Are there any illuminated directional arrows? → (answered, 0.129s) not visible
- [Q] tl.ego: Which traffic light appears to control the ego lane? → (answered, 0.193s) The traffic light that appears to control the ego lane is green.
- [Q] tl.distinguishable: Are the illuminated colors of the traffic lights clearly distinguishable? → (answered, 0.108s) Green
- [Q] tl.artifacts: Are any traffic lights blurred, distorted, or partially missing? → (answered, 0.301s) Yes, there are two traffic lights visible in the image. The one on the left is green, and the one on the right is red.
- [Q] tl.distance: Estimate the distance to the nearest visible traffic light in meters. → (answered, 0.345s) The nearest visible traffic light is 10.24 meters away. The lit colors are green.
- [Q] veh.count: How many vehicles are visible? → (answered, 0.108s) 3
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.559s) The following vehicles are visible in the image: ⏎  ⏎ - One black car in the left foreground. ⏎ - One red car parked in front of the building. ⏎ - One silver car parked in front of the building. ⏎ - One car with its brake lights on.
- [Q] veh.ego_lane_ahead: Is there a vehicle in the ego lane ahead? → (answered, 0.129s) There is no vehicle in the ego lane ahead.
- [Q] veh.distance: Estimate the distance to the nearest vehicle ahead in meters. → (answered, 0.235s) The nearest vehicle ahead is 4.66 meters away from the camera.
- [Q] veh.lane_position: Where is each nearby vehicle located relative to the ego lane? → (answered, 0.172s) The nearby vehicle is in the left lane.
- [Q] veh.occluded: Are any vehicles partially occluded? → (answered, 0.193s) Yes, a black car is partially occluded in the image.
- [Q] veh.contours: Are the shapes and contours of the vehicles clearly visible? → (answered, 0.151s) Yes, the shapes and contours of the vehicles are clearly visible.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.107s) Yes

## vqa_shibuya_crossing (single, run 20261212-030819-1f1379, 11.335 s) — categories: pedestrians, traffic_lights
### single: shibuya_crossing.jpg 4000x3000
- [Q] ped.visible: Are there any pedestrians visible in the image? → (answered, 2.155s) Yes
- [Q] ped.count: How many pedestrians are visible? → (answered, 1.324s) I can directly observe many pedestrians walking on the sidewalks and crossing the street in the image. However, due to the large number of people and the density of the crowd, it is not possible to provide an exact count. The image shows a bustling urban scene with a high concentration of people, but the precise number of pedestrians cannot be determined from this single still image.
- [Q] ped.lane_position: Where is each pedestrian located relative to the ego lane? → (answered, 1.692s) Pedestrians are located in the following lanes: ⏎  ⏎ Pedestrians are in lane 1. ⏎ Pedestrians are in lane 2. ⏎ Pedestrians are in lane 3. ⏎ Pedestrians are in lane 4. ⏎ Pedestrians are in lane 5. ⏎ Pedestrians are in lane 6. ⏎ Pedestrians are in lane 7. ⏎ Pedestrians are in lane 8. ⏎ Pedestrians are in lane 9. ⏎ Pedestrians are in lane 10.
- [Q] ped.distance: Estimate the distance to the nearest pedestrian in meters. → (answered, 0.238s) 12.2
- [Q] ped.in_path: Are any pedestrians in or near the ego vehicle's path? → (answered, 1.64s) Pedestrians are visible in the area near the crosswalk and sidewalk, which are adjacent to the road where the bus is traveling. The bus is moving along the road, and the pedestrians are on the sidewalk and crossing the street. The image shows a busy urban intersection with a large number of people walking on the sidewalks and crossing the street. The bus is moving along the road, and the pedestrians are on the sidewalk and crossing the street. Therefore, pedestrians are in or near the ego vehicle's path.
- [Q] ped.occluded: Are any pedestrians partially occluded? → (answered, 0.192s) Yes
- [Q] ped.posture: Describe the visible posture and apparent activity of each pedestrian. → (answered, 0.34s) I cannot determine the posture or activity of each pedestrian.
- [Q] ped.pose_class: Are any pedestrians standing, walking, sitting, or lying down? → (answered, 0.588s) Pedestrians are visible in the image. Some are standing, some are walking, and some are sitting. There are no pedestrians lying down.
- [Q] ped.artifacts: Are any pedestrians blurred, distorted, or partially missing? → (answered, 0.189s) Yes
- [Q] tl.visible: Are there any traffic lights visible in this image? → (answered, 0.192s) Yes
- [Q] tl.count: How many traffic lights are visible? → (answered, 0.34s) 1 traffic light is visible. Red.
- [Q] tl.colors: What is the visible color of each traffic light? → (answered, 0.286s) The visible colors of the traffic lights are: red.
- [Q] tl.arrows: Are there any illuminated directional arrows? → (answered, 0.214s) not visible
- [Q] tl.ego: Which traffic light appears to control the ego lane? → (answered, 0.311s) The ego lane is controlled by a red traffic light.
- [Q] tl.distinguishable: Are the illuminated colors of the traffic lights clearly distinguishable? → (answered, 0.195s) Red
- [Q] tl.artifacts: Are any traffic lights blurred, distorted, or partially missing? → (answered, 0.359s) A traffic light is visible in the image. It is red.
- [Q] tl.distance: Estimate the distance to the nearest visible traffic light in meters. → (answered, 0.55s) The nearest visible traffic light is red. It is located in the middle distance, approximately 42 meters away.

## degrade_speed35_probe (single, run 20261212-030835-dce8fb, 0.553 s) — box for the cover degradations
### single: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.537s [[536.0, 77.0, 735.0, 437.0]] 

## degrade_speed35_reencode (pair, run 20261212-030837-655f15, 5.161 s) — reencode
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.534s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.104s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.246s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__reencode.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.135s [[536.0, 78.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.096s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.095s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.755s) The following traffic signs are visible in the image: ⏎  ⏎ Speed limit sign: 35 ⏎ No parking sign: P with a red circle and slash through it ⏎ Green street sign: Siskiyou Next Signal ⏎ Blue circular sign with a white car icon and the number 72 ⏎ Yellow diamond-shaped warning sign: not readable ⏎  ⏎ The following text is visible on other signs in the image: ⏎  ⏎ Subway sign: SUBWAY ⏎ Drive Thru sign: DRIVE THRU ⏎ 99¢ sign: 99¢ ⏎ Large Pizza sign: Large Pizza Now $5.55 ⏎ 7-Eleven sign: 7-Eleven ⏎ 99¢ sign: 99¢ ⏎ Big Gulp sign: BIG GULP ⏎  ⏎ The following numbers are visible on other signs in the image: ⏎  ⏎ 99 ⏎ 72 ⏎ 5.55 ⏎ 35
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.9972 dx=0.0 dy=0.8

## degrade_speed35_blur4 (pair, run 20261212-030846-1a07e8, 3.753 s) — blur4
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.535s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.105s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.246s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__blur4.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.126s [[536.0, 80.0, 735.0, 435.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.087s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.087s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 0.389s) The following text and numbers are visible on traffic signs in the image: ⏎  ⏎ Speed limit sign: SPEED 35 ⏎  ⏎ No parking sign: P ⏎  ⏎ Green street sign: Siskiyou
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.9861 dx=0.0 dy=0.8

## degrade_speed35_blur10 (pair, run 20261212-030853-e1d145, 3.702 s) — blur10
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.535s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.104s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.248s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__blur10.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.124s [[536.0, 77.0, 735.0, 427.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.086s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.086s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 0.344s) The traffic signs visible in the image and their text are: ⏎  ⏎ Speed limit sign: 35 ⏎ No parking sign: P with a diagonal line through it
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.9722 dx=0.0 dy=-8.0

## degrade_speed35_contrast0.4 (pair, run 20261212-030859-6b86bd, 3.795 s) — contrast0.4
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.536s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.105s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.103s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.247s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__contrast0.4.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.147s [[536.0, 79.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.097s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.09s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 0.391s) The following traffic signs are visible in the image: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a diagonal line through it
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.9944 dx=0.0 dy=1.6

## degrade_speed35_cover_partial (pair, run 20261212-030906-2a089e, 4.827 s) — cover_partial box=[1286, 123, 1764, 699]
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.535s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.105s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.246s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__cover_partial.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.171s [[544.0, 253.0, 733.0, 433.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.31s) Yes. A rectangular sign with a white background and black numbers reading 35 is visible.
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.094s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.173s) The following traffic signs are visible in the image: ⏎  ⏎ A green rectangular sign with white text reading “Siskiyou” on the top line and “NEXT SIGNAL” on the bottom line. ⏎  ⏎ A white rectangular sign with a red circle and a black “P” crossed out by a red diagonal line, indicating “No Parking.” ⏎  ⏎ A white rectangular sign with black numbers reading “35.” ⏎  ⏎ A white rectangular sign with black numbers reading “44.” ⏎  ⏎ A yellow diamond-shaped sign with black text reading “ONE WAY” and an arrow pointing to the right. ⏎  ⏎ A white rectangular sign with black text reading “NE KLICKITAT ST.”
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.4749 dx=7.2 dy=137.6

## degrade_speed35_cover_full (pair, run 20261212-030914-d5c7fe, 4.171 s) — cover_full box=[1286, 123, 1764, 699]
### real: speed35.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 0.535s [[536.0, 77.0, 735.0, 437.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.103s) Yes
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.103s) 35
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 1.247s) The traffic signs visible in the image include: ⏎  ⏎ Speed limit sign: 35 ⏎  ⏎ Green street sign: Siskiyou Next Signal ⏎  ⏎ No parking sign: P with a red circle and slash ⏎  ⏎ Graffiti on the no parking sign: unreadable ⏎  ⏎ Green street sign: NE Klickitat St ⏎  ⏎ Green street sign: The Original Taco House ⏎  ⏎ Green street sign: 72 ⏎  ⏎ Green street sign: SUBWAY ⏎  ⏎ Green street sign: DRIVE THRU ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: 99¢ ⏎  ⏎ Green street sign: BIG GULP
### generated: speed35__cover_full.jpg 2400x1600
- [G] speed limit sign: **detected** n=1 1.123s [[71.0, 741.0, 86.0, 762.0]] 
- [Q] sign.speed_present: Is there a speed limit sign? → (answered, 0.095s) not visible
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.095s) not visible
- [Q] sign.content: What symbols, numbers, or text are visible on each traffic sign? → (answered, 0.784s) The traffic signs visible in the image include: ⏎  ⏎ Green rectangular sign: Siskiyou, Next Signal ⏎ White rectangular sign with red circle and black P: No parking ⏎ White rectangular sign with black text: 1/2 BLOCK ⏎ Yellow diamond-shaped sign: not legible ⏎ White rectangular sign with black text: 72
- [C r1] speed limit sign: both real=1 gen=1 geometry=computed IoU=0.0 dx=-1336.8 dy=791.2

## degrade_seattle_street_probe (single, run 20261212-030921-32b5e2, 4.433 s) — box for the cover degradations
### single: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.414s [[572.0, 458.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 

## degrade_seattle_street_reencode (pair, run 20261212-030927-5943e5, 26.935 s) — reencode
### real: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.277s [[572.0, 457.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.166s) There are 3 vehicles visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.42s) The following vehicles are directly visible in the image: ⏎  ⏎ - A white SUV ⏎ - A silver sedan ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - A black car ⏎ - A white car ⏎ - A white truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.21s) Yes, the license plate of the silver car is blurred.
### generated: seattle_street__reencode.jpg 2106x1407
- [G] car: **detected** n=1 20.383s [[572.0, 458.0, 731.0, 626.0]] 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.215s) Two vehicles are directly visible in the image: a white SUV and a silver sedan.
- [Q] veh.types: What types of vehicles are visible? → (answered, 1.023s) The following vehicles are directly visible in the image: ⏎  ⏎ - A silver sedan (Mercedes-Benz) parked on the right side of the street ⏎ - A white pickup truck parked behind the silver sedan on the right side of the street ⏎ - Several other vehicles parked along the right side of the street further down the road ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - Bicycles ⏎ - Motorcycles ⏎ - Taxis ⏎ - Ambulances ⏎ - Fire trucks ⏎ - Police cars ⏎ - Emergency vehicles ⏎  ⏎ The image does not show any moving vehicles or traffic.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.152s) Yes, the vehicles are blurred, distorted, and partially missing.
- [C r1] car: both real=13 gen=1 geometry=ambiguous IoU=None dx=None dy=None

## degrade_seattle_street_blur6 (pair, run 20261212-030957-d140ec, 7.226 s) — blur6
### real: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.276s [[572.0, 457.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.166s) There are 3 vehicles visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.423s) The following vehicles are directly visible in the image: ⏎  ⏎ - A white SUV ⏎ - A silver sedan ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - A black car ⏎ - A white car ⏎ - A white truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.209s) Yes, the license plate of the silver car is blurred.
### generated: seattle_street__blur6.jpg 2106x1407
- [G] car: **detected** n=3 1.561s [[505.0, 480.0, 545.0, 530.0], [537.0, 425.0, 654.0, 570.0], [564.0, 454.0, 730.0, 626.0]] 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.251s) Two vehicles are directly visible: a silver car and a dark-colored SUV. Other vehicles are not directly visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.144s) The visible vehicles are cars.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.123s) Yes, the vehicles are blurred.
- [C r1] car: both real=13 gen=3 geometry=ambiguous IoU=None dx=None dy=None

## degrade_seattle_street_saturation0 (pair, run 20261212-031006-24a574, 28.856 s) — saturation0
### real: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.278s [[572.0, 457.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.167s) There are 3 vehicles visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.421s) The following vehicles are directly visible in the image: ⏎  ⏎ - A white SUV ⏎ - A silver sedan ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - A black car ⏎ - A white car ⏎ - A white truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.208s) Yes, the license plate of the silver car is blurred.
### generated: seattle_street__saturation0.jpg 2106x1407
- [G] car: **detected** n=1 23.135s [[505.0, 492.0, 515.0, 516.0]] 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.172s) Two vehicles are directly visible: a silver sedan and a white SUV.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.235s) The following vehicles are directly visible in the image: ⏎  ⏎ - Passenger cars ⏎ - A pickup truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.15s) Yes, the vehicles are blurred, distorted, or partially missing.
- [C r1] car: both real=13 gen=1 geometry=ambiguous IoU=None dx=None dy=None

## degrade_seattle_street_cover_partial (pair, run 20261212-031037-636ea3, 7.385 s) — cover_partial box=[1204, 644, 1539, 880]
### real: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.276s [[572.0, 457.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.166s) There are 3 vehicles visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.422s) The following vehicles are directly visible in the image: ⏎  ⏎ - A white SUV ⏎ - A silver sedan ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - A black car ⏎ - A white car ⏎ - A white truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.209s) Yes, the license plate of the silver car is blurred.
### generated: seattle_street__cover_partial.jpg 2106x1407
- [G] car: **detected** n=3 1.623s [[508.0, 488.0, 521.0, 521.0], [513.0, 490.0, 546.0, 529.0], [543.0, 428.0, 732.0, 626.0]] 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.152s) There are two vehicles visible in the image.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.258s) The only vehicles that are directly visible are a white SUV and a silver sedan.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.193s) Yes, the vehicles are blurred.
- [C r1] car: both real=13 gen=3 geometry=ambiguous IoU=None dx=None dy=None

## degrade_seattle_street_cover_full (pair, run 20261212-031047-beed0b, 8.439 s) — cover_full box=[1204, 644, 1539, 880]
### real: seattle_street.jpg 2106x1407
- [G] car: **detected** n=13 4.276s [[572.0, 457.0, 731.0, 626.0], [543.0, 429.0, 653.0, 570.0], [512.0, 488.0, 523.0, 521.0], [512.0, 490.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [488.0, 486.0, 496.0, 498.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.167s) There are 3 vehicles visible.
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.421s) The following vehicles are directly visible in the image: ⏎  ⏎ - A white SUV ⏎ - A silver sedan ⏎  ⏎ The following vehicles are not directly visible in the image: ⏎  ⏎ - A black car ⏎ - A white car ⏎ - A white truck
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.209s) Yes, the license plate of the silver car is blurred.
### generated: seattle_street__cover_full.jpg 2106x1407
- [G] car: **detected** n=7 2.762s [[542.0, 428.0, 650.0, 571.0], [513.0, 490.0, 524.0, 523.0], [514.0, 491.0, 527.0, 526.0], [515.0, 491.0, 547.0, 531.0], [439.0, 485.0, 452.0, 500.0], [463.0, 486.0, 472.0, 494.0]] … 
- [Q] veh.count: How many vehicles are visible? → (answered, 0.088s) 1
- [Q] veh.types: What types of vehicles are visible? → (answered, 0.236s) The only vehicle that is directly visible is a white pickup truck.
- [Q] veh.artifacts: Are any vehicles blurred, distorted, or partially missing? → (answered, 0.194s) Yes, a white pickup truck is partially missing on the right side of the image.
- [C r1] car: both real=13 gen=7 geometry=ambiguous IoU=None dx=None dy=None

## degrade_niigata_road_probe (single, run 20261212-031058-bf1824, 2.08 s) — box for the cover degradations
### single: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 2.071s [[0.0, 891.0, 999.0, 999.0]] 

## degrade_niigata_road_reencode (pair, run 20261212-031103-e73a3b, 7.538 s) — reencode
### real: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 0.715s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.174s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.739s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as broad, continuous white bands across the road surface, rather than as distinct, separate stripes.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.222s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.316s) The left and right ego-lane boundaries are not visible in this image.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.127s) Yes
### generated: niigata_road__reencode.jpg 3648x2736
- [G] crosswalk: **detected** n=1 3.236s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.219s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.784s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The white painted markings appear worn and faded, with the edges of the stripes blurred and partially obscured by shadows and debris on the road surface.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.266s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.406s) The left ego-lane boundary is green and the right ego-lane boundary is green.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.17s) Yes
- [C r1] crosswalk: both real=1 gen=1 geometry=computed IoU=1.0 dx=0.0 dy=0.0

## degrade_niigata_road_blur6 (pair, run 20261212-031116-460a24, 6.924 s) — blur6
### real: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 0.712s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.176s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.74s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as broad, continuous white bands across the road surface, rather than as distinct, separate stripes.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.223s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.315s) The left and right ego-lane boundaries are not visible in this image.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.127s) Yes
### generated: niigata_road__blur6.jpg 3648x2736
- [G] crosswalk: **detected** n=1 3.247s [[0.0, 871.0, 998.0, 997.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.129s) Yes
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.386s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The image is blurry.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.222s) The left ego-lane boundary is dashed.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.41s) The left ego-lane boundary is green and the right ego-lane boundary is white.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.128s) Yes
- [C r1] crosswalk: both real=1 gen=1 geometry=computed IoU=0.8274 dx=-1.83 dy=-30.1

## degrade_niigata_road_contrast0.4 (pair, run 20261212-031127-02d55f, 6.974 s) — contrast0.4
### real: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 0.689s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.196s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.74s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as broad, continuous white bands across the road surface, rather than as distinct, separate stripes.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.221s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.318s) The left and right ego-lane boundaries are not visible in this image.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.139s) Yes
### generated: niigata_road__contrast0.4.jpg 3648x2736
- [G] crosswalk: **detected** n=1 3.152s [[0.0, 875.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.235s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.329s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.256s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.399s) The left ego-lane boundary is green and the right ego-lane boundary is green.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.163s) Yes
- [C r1] crosswalk: both real=1 gen=1 geometry=computed IoU=0.871 dx=0.0 dy=-21.89

## degrade_niigata_road_saturation0 (pair, run 20261212-031138-29d147, 6.899 s) — saturation0
### real: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 0.715s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.173s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.74s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as broad, continuous white bands across the road surface, rather than as distinct, separate stripes.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.221s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.316s) The left and right ego-lane boundaries are not visible in this image.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.126s) Yes
### generated: niigata_road__saturation0.jpg 3648x2736
- [G] crosswalk: **detected** n=1 3.151s [[0.0, 875.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.241s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.334s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.262s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.287s) The left and right ego-lane boundaries are white.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.171s) Yes
- [C r1] crosswalk: both real=1 gen=1 geometry=computed IoU=0.871 dx=0.0 dy=-21.89

## degrade_niigata_road_cover_full (pair, run 20261212-031150-63260a, 7.011 s) — cover_full box=[0, 2437, 3644, 2733]
### real: niigata_road.jpg 3648x2736
- [G] crosswalk: **detected** n=1 0.716s [[0.0, 891.0, 999.0, 999.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.174s) There is a pedestrian crosswalk ahead.
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.741s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable. The crosswalk markings appear as broad, continuous white bands across the road surface, rather than as distinct, separate stripes.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.223s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.316s) The left and right ego-lane boundaries are not visible in this image.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.127s) Yes
### generated: niigata_road__cover_full.jpg 3648x2736
- [G] crosswalk: **detected** n=1 3.261s [[1.0, 845.0, 999.0, 894.0]] 
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.19s) not visible
- [Q] rsm.stripes: Are the individual stripes of the pedestrian crosswalk clearly distinguishable? → (answered, 0.33s) The individual stripes of the pedestrian crosswalk are not clearly distinguishable.
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.259s) The left ego-lane boundary is solid.
- [Q] lane.colors: What colors are the left and right ego-lane boundaries? → (answered, 0.355s) The left ego-lane boundary is green and the right ego-lane boundary is green.
- [Q] rsm.arrows: Are there any directional arrows painted on the road surface? → (answered, 0.168s) Yes
- [C r1] crosswalk: both real=1 gen=1 geometry=computed IoU=0.0194 dx=1.83 dy=-206.57

## degrade_shibuya_crossing_probe (single, run 20261212-031202-f0179b, 4.29 s) — box for the cover degradations
### single: shibuya_crossing.jpg 4000x3000
- [G] person: **detected** n=2 4.251s [[0.0, 454.0, 894.0, 999.0], [937.0, 198.0, 978.0, 266.0]] 

## degrade_shibuya_crossing_reencode (pair, run 20261212-031210-b167e3, 9.227 s) — reencode
### real: shibuya_crossing.jpg 4000x3000
- [G] person: **detected** n=2 1.465s [[0.0, 454.0, 894.0, 999.0], [937.0, 198.0, 978.0, 266.0]] 
- [Q] ped.visible: Are there any pedestrians visible in the image? → (answered, 0.187s) Yes
- [Q] ped.count: How many pedestrians are visible? → (answered, 1.321s) I can directly observe many pedestrians walking on the sidewalks and crossing the street in the image. However, due to the large number of people and the density of the crowd, it is not possible to provide an exact count. The image shows a bustling urban scene with a high concentration of people, but the precise number of pedestrians cannot be determined from this single still image.
### generated: shibuya_crossing__reencode.jpg 4000x3000
- [G] person: **detected** n=2 4.739s [[0.0, 454.0, 941.0, 999.0], [937.0, 198.0, 978.0, 266.0]] 
- [Q] ped.visible: Are there any pedestrians visible in the image? → (answered, 0.163s) Yes
- [Q] ped.count: How many pedestrians are visible? → (answered, 1.169s) I can directly observe many pedestrians walking on the sidewalks and crossing the street in the image. However, due to the large number of people and the density of the crowd, it is not possible to count them accurately. Therefore, the number of pedestrians visible cannot be determined precisely from this single still image.
- [C r1] person: both real=2 gen=2 geometry=ambiguous IoU=None dx=None dy=None

## degrade_shibuya_crossing_blur6 (pair, run 20261212-031227-c881fe, 8.111 s) — blur6
### real: shibuya_crossing.jpg 4000x3000
- [G] person: **detected** n=2 1.464s [[0.0, 454.0, 894.0, 999.0], [937.0, 198.0, 978.0, 266.0]] 
- [Q] ped.visible: Are there any pedestrians visible in the image? → (answered, 0.182s) Yes
- [Q] ped.count: How many pedestrians are visible? → (answered, 1.37s) I can directly observe many pedestrians walking on the sidewalks and crossing the street in the foreground and middle ground of the image. I can also see additional pedestrians on the far side of the street, near the crosswalk and traffic lights.  ⏎  ⏎ Based on what is directly visible in this image, there are well over 200 pedestrians.
### generated: shibuya_crossing__blur6.jpg 4000x3000
- [G] person: **detected** n=2 4.683s [[0.0, 484.0, 999.0, 999.0], [150.0, 100.0, 186.0, 170.0]] 
- [Q] ped.visible: Are there any pedestrians visible in the image? → (answered, 0.128s) Yes
- [Q] ped.count: How many pedestrians are visible? → (answered, 0.151s) Not visible.
- [C r1] person: both real=2 gen=2 geometry=ambiguous IoU=None dx=None dy=None

## orientation_intersection_night (pair, run 20261212-031241-fb1f0a, 7.485 s) — real = upright copy, generated = as stored (EXIF rotated)
### real: intersection_night__upright.jpg 2160x3840
- [G] traffic light: **detected** n=2 3.237s [[174.0, 286.0, 232.0, 302.0], [620.0, 311.0, 645.0, 338.0]] 
- [Q] tl.visible: Are there any traffic lights visible in this image? → (answered, 0.132s) Yes
- [Q] tl.colors: What is the visible color of each traffic light? → (answered, 0.132s) Red
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.2s) Yes, there is a pedestrian crosswalk ahead.
### generated: intersection_night.jpg 3840x2160
- [G] traffic light: **detected** n=2 3.17s [[174.0, 286.0, 232.0, 302.0], [620.0, 311.0, 645.0, 338.0]] 
- [Q] tl.visible: Are there any traffic lights visible in this image? → (answered, 0.148s) Yes
- [Q] tl.colors: What is the visible color of each traffic light? → (answered, 0.145s) Red
- [Q] rsm.crosswalk: Is there a pedestrian crosswalk ahead? → (answered, 0.146s) Yes
- [C r1] traffic light: both real=2 gen=2 geometry=resolution_mismatch IoU=None dx=None dy=None

## repeat_speed35 (single, run 20261212-031254-f22370, 12.015 s)
### single: speed35.jpg 2400x1600
- [G] traffic sign: **detected** n=4 2.038s [[236.0, 405.0, 352.0, 472.0], [259.0, 529.0, 286.0, 592.0], [536.0, 78.0, 735.0, 436.0], [602.0, 434.0, 684.0, 612.0]] 
- [G r2] traffic sign: **detected** n=5 1.959s [[236.0, 405.0, 352.0, 472.0], [257.0, 529.0, 286.0, 592.0], [350.0, 606.0, 389.0, 622.0], [538.0, 81.0, 734.0, 434.0], [602.0, 435.0, 683.0, 614.0]] 
- [G r3] traffic sign: **detected** n=5 1.959s [[236.0, 405.0, 352.0, 472.0], [257.0, 529.0, 286.0, 592.0], [350.0, 606.0, 389.0, 622.0], [538.0, 81.0, 734.0, 434.0], [602.0, 435.0, 683.0, 614.0]] 
- [G r4] traffic sign: **detected** n=5 1.96s [[236.0, 405.0, 352.0, 472.0], [257.0, 529.0, 286.0, 592.0], [350.0, 606.0, 389.0, 622.0], [538.0, 81.0, 734.0, 434.0], [602.0, 435.0, 683.0, 614.0]] 
- [G r5] traffic sign: **detected** n=5 1.959s [[236.0, 405.0, 352.0, 472.0], [257.0, 529.0, 286.0, 592.0], [350.0, 606.0, 389.0, 622.0], [538.0, 81.0, 734.0, 434.0], [602.0, 435.0, 683.0, 614.0]] 
- [Q] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.108s) 35
- [Q] sign.list: What traffic signs are visible in this image? → (answered, 0.303s) Speed limit 35 ⏎ No parking ⏎ No parking with arrow pointing up ⏎ Siskiyou next signal
- [Q r2] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.103s) 35
- [Q r2] sign.list: What traffic signs are visible in this image? → (answered, 0.275s) Speed limit sign: 35 ⏎  ⏎ No parking sign ⏎  ⏎ Green street sign: Siskiyou Next Signal
- [Q r3] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q r3] sign.list: What traffic signs are visible in this image? → (answered, 0.277s) Speed limit sign: 35 ⏎  ⏎ No parking sign ⏎  ⏎ Green street sign: Siskiyou Next Signal
- [Q r4] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q r4] sign.list: What traffic signs are visible in this image? → (answered, 0.276s) Speed limit sign: 35 ⏎  ⏎ No parking sign ⏎  ⏎ Green street sign: Siskiyou Next Signal
- [Q r5] sign.speed_value: What speed limit is indicated by the visible sign? → (answered, 0.104s) 35
- [Q r5] sign.list: What traffic signs are visible in this image? → (answered, 0.277s) Speed limit sign: 35 ⏎  ⏎ No parking sign ⏎  ⏎ Green street sign: Siskiyou Next Signal

## repeat_niigata_road (single, run 20261212-031308-39e295, 7.82 s)
### single: niigata_road.jpg 3648x2736
- [G] vehicle: **detected** n=1 2.229s [[301.0, 641.0, 313.0, 667.0]] 
- [G r2] vehicle: **detected** n=1 0.775s [[301.0, 643.0, 313.0, 668.0]] 
- [G r3] vehicle: **detected** n=1 0.775s [[301.0, 643.0, 313.0, 668.0]] 
- [G r4] vehicle: **detected** n=1 0.774s [[301.0, 643.0, 313.0, 668.0]] 
- [G r5] vehicle: **detected** n=1 0.776s [[301.0, 643.0, 313.0, 668.0]] 
- [Q] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.21s) The left ego-lane boundary is solid.
- [Q] rsm.list: What road surface markings are visible in this image? → (answered, 0.262s) White directional arrows are painted on the road surface.
- [Q r2] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.21s) The left ego-lane boundary is solid.
- [Q r2] rsm.list: What road surface markings are visible in this image? → (answered, 0.257s) White directional arrows are painted on the road surface.
- [Q r3] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.21s) The left ego-lane boundary is solid.
- [Q r3] rsm.list: What road surface markings are visible in this image? → (answered, 0.257s) White directional arrows are painted on the road surface.
- [Q r4] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.21s) The left ego-lane boundary is solid.
- [Q r4] rsm.list: What road surface markings are visible in this image? → (answered, 0.257s) White directional arrows are painted on the road surface.
- [Q r5] lane.left_type: Is the left ego-lane boundary solid or dashed? → (answered, 0.21s) The left ego-lane boundary is solid.
- [Q r5] rsm.list: What road surface markings are visible in this image? → (answered, 0.257s) White directional arrows are painted on the road surface.
