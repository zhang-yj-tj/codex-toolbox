using System;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
public class WpfFixture {
 [STAThread] public static void Main(string[] args) {
  string output=args[0];var app=new Application();
  var window=new Window {Title="Codex CoWork taskbar fixture "+Path.GetFileName(output),Width=480,Height=250,ShowActivated=false,ShowInTaskbar=true,Topmost=false,Background=Brushes.LightCyan};
  var panel=new StackPanel {Margin=new Thickness(24)};
  var edit=new TextBox {Text="initial",Height=30};edit.SetValue(System.Windows.Automation.AutomationProperties.AutomationIdProperty,"input");
  var button=new Button {Content="Commit background value",Height=36,Margin=new Thickness(0,12,0,0)};
  var label=new TextBlock {Text="waiting",Margin=new Thickness(0,12,0,0)};
  button.Click+=delegate {label.Text="committed: "+edit.Text;File.WriteAllText(Path.Combine(output,"committed.txt"),edit.Text);};
  panel.Children.Add(edit);panel.Children.Add(button);panel.Children.Add(label);window.Content=panel;
  window.ContentRendered+=delegate {File.WriteAllText(Path.Combine(output,"fixture-ready.txt"),"ready");};
  var timer=new System.Windows.Threading.DispatcherTimer {Interval=TimeSpan.FromSeconds(120)};timer.Tick+=delegate{window.Close();};timer.Start();
  app.Run(window);
 }
}
