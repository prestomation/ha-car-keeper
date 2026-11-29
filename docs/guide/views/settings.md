# Settings

The settings page of the Cars tab has the distance unit of a new car and the starter
jobs. Only an admin can change the settings. Open the Cars tab, then select **Settings**.

![The settings page of the Cars tab](../../images/settings-desktop.png)

## Distance unit of a new car

Select kilometers or miles, then select **Save**. This unit applies only to a new car. Each
existing car keeps its own unit. To change the unit of 1 car, edit the car. Car Keeper then
converts each distance of that car.

The config entry has the same option. Open **Settings → Devices & services → Car Keeper**
and select **Configure**.

## Starter jobs

A starter job is a common job with a common interval. When you add a car, Car Keeper
offers the starter jobs that fit its fuel type.

1. Select or clear the check box of a job. A cleared job is not offered for a new car.
2. Type the distance interval, the time interval, or both.
3. Select **Save**.

A change to a starter job does not change the jobs of a car that you added. To add starter
jobs to a car later, use the `car_keeper.apply_templates` service. Read
[Services](../automation/services.md).

## Home Keeper presets

Below the starter jobs, the settings page shows the Home Keeper presets for car
integrations. Read [Home Keeper presets](../cars/presets.md).

## Settings on a phone

<img src="../../images/settings-mobile.png" alt="The settings page on a phone" width="300">
