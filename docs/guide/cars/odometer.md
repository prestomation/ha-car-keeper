# Odometer

Each car has 1 odometer, in the unit of the car: kilometers or miles. Every job with a
distance counts from it.

## Type a reading

Type the new reading in **Odometer** and select **Save**. Every Home Assistant user can do
this, on the page of the car or on the car card.

The largest reading is 10,000,000. An odometer cannot go down. A lower value shows an error, and
the odometer keeps its value.
A service with a reading above the odometer also moves the odometer. If an admin corrects or
deletes that service, the odometer moves too. It goes to the last reading that is left. If there
is a newer reading, the odometer stays. A reading that Car Keeper took from the wrong odometer, for
a service with no typed reading or for a new job, changes too.

## Read a sensor

A car integration can report the odometer. In **Car details**, select **Edit**. Then set
**Odometer source** to **A sensor** and type the entity id of the sensor. Car Keeper
converts the unit of the sensor to the unit of the car.

A sensor that reports 1 lower value is noise, and Car Keeper ignores it. 2 lower values in
a row show a repair issue. Then check the sensor. If the car has a new instrument cluster,
correct the odometer.

## Correct the odometer

Only an admin can correct the odometer. A correction can also be lower than the last
reading.

1. On the page of the car, select **Correct odometer**.
2. Type the true reading.
3. If a sensor reports the odometer and the car has a new instrument cluster, type the
   offset: the true reading minus the value that the sensor shows now. Car Keeper adds the
   offset to each value of the sensor.
4. Select **Save**.

The form saves only the fields that you change. A change of only the offset keeps
the reading. Car Keeper then uses the offset from the next value of the sensor.

The service `car_keeper.correct_odometer` does the same. Give it a reading, an offset, or both.

![The form that corrects the odometer](../../images/correct-odometer-desktop.png)

If you rename the sensor in Home Assistant, the car follows it. A sensor that has no reading
for some days shows a repair issue. Then repair its integration or select another sensor.

## The odometer sensor

Each car has the entity **Odometer** with the reading. Home Keeper uses this entity for
each distance task, so a car with no car integration also has distance reminders.
